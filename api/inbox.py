"""Local sync, model management, drafts and mailbox Q&A."""
from contextlib import closing
from threading import Lock, Thread
from typing import Literal
from urllib.parse import urlparse
import sqlite3

import requests
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from api.auth_jwt import get_current_user
from config.settings import OLLAMA_BASE_URL, OLLAMA_MODEL
from data import knowledge, mail_sync, store

router = APIRouter(prefix="/api")
_jobs = {}
_guard = Lock()


class Query(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    model: str = Field(default="", max_length=140)
    ask: bool = False
    semantic: bool = False


@router.post("/search")
def search(request: Query, user: str = Depends(get_current_user)):
    try:
        return knowledge.search(user, request.query, ask=request.ask, semantic=request.semantic, model=request.model)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


class Import(BaseModel):
    history: bool = False
    mode: Literal["standard", "hr"] = "standard"
    model: str = Field(default="", max_length=140)
    reclassify: bool = False


def _update(user, **fields):
    with _guard:
        _jobs[user].update(fields)


def _sync(user, options):
    from auth.gmail_auth import get_gmail_service
    try:
        mail_sync.sync(user, get_gmail_service(user), options.history, lambda **v: _update(user, **v))
    except Exception:
        _update(user, running=False, error="Import interrupted. Check Gmail access and your connection, then retry.")
        return
    try:
        model = options.model or OLLAMA_MODEL
        response = requests.get(OLLAMA_BASE_URL + "/api/tags", timeout=4)
        response.raise_for_status()
        names = [m["name"] for m in response.json()["models"]]
        if not any(n in (model, model + ":latest") for n in names) or "cloud" in model.lower():
            raise ValueError("Missing local model")
    except (requests.RequestException, ValueError, KeyError):
        _update(user, running=False, notice="Mail synced. Choose an installed local model in Settings to classify it.")
        return
    try:
        from pipeline.graph import classify_email
        with closing(store._conn()) as con:
            con.row_factory = sqlite3.Row
            where = "hr_category IS NULL" if options.mode == "hr" else "status != 'classified' OR classification_mode='hr'"
            if options.reclassify:
                where = "1"
            rows = con.execute(f"""SELECT * FROM emails WHERE owner_email=? AND is_sent=0
                AND ({where}) ORDER BY (status='pending') DESC, received_at DESC LIMIT 200""", (user,)).fetchall()
        _update(user, total=len(rows))
        failures = 0
        for i, row in enumerate(rows):
            result = classify_email(dict(row), options.mode, user, model)
            failures += int(result.get("status") != "classified")
            _update(user, processed=i+1)
        notice = f"{failures} messages need manual review. Check your local model." if failures else ""
        _update(user, running=False, notice=notice)
    except Exception:
        _update(user, running=False, error="Mail imported. Classification interrupted. Retry from Settings.")


@router.post("/sync")
def sync(request: Import, user: str = Depends(get_current_user)):
    with _guard:
        if not _jobs.get(user, {}).get("running"):
            _jobs[user] = dict(running=True, imported=0, processed=0)
            Thread(target=_sync, args=(user,request), daemon=True).start()
        return dict(_jobs[user])


@router.get("/sync")
def sync_status(user: str = Depends(get_current_user)):
    with _guard:
        return dict(_jobs.get(user, {"running": False}))


class Model(BaseModel):
    name: Literal["llama3.2:1b", "llama3.2:3b", "llama3", "nomic-embed-text"]


@router.post("/models/install")
def install(request: Model, user: str = Depends(get_current_user)):
    if urlparse(OLLAMA_BASE_URL).hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise HTTPException(400, "Model downloads require local Ollama.")
    try:
        response = requests.post(OLLAMA_BASE_URL+"/api/pull", json={"name":request.name, "stream":False}, timeout=1800)
        response.raise_for_status()
        if response.json().get("status") != "success":
            raise ValueError()
        return {"ok": True}
    except (ValueError, requests.RequestException) as exc:
        raise HTTPException(503, "Download failed. Check Ollama and disk space.") from exc


class Draft(BaseModel):
    to: str = Field(pattern=r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$", max_length=254)
    subject: str = Field(pattern=r"^[^\r\n]*$", max_length=500)
    body: str = Field(min_length=1, max_length=100000)


@router.post("/drafts")
def draft(request: Draft, user: str = Depends(get_current_user)):
    from auth.gmail_compose import gmail_create_draft
    try:
        return {"id":gmail_create_draft("", request.to, request.subject, request.body, user)}
    except Exception as exc:
        raise HTTPException(502, "Unable to create draft. Check your Gmail permissions.") from exc


class Summary(BaseModel):
    model: str = Field(default="", max_length=140)
    email_id: str | None = None


@router.post("/summary")
def summarize(options: Summary, user: str = Depends(get_current_user)):
    from data.workflows import workspace
    from pipeline.local_qa import answer

    if options.email_id:
        row = store.load_email_record(options.email_id, user)
        if not row:
            raise HTTPException(404, "Message not found")
        rows = [row]
        question = "Summarize the email in two sentences. Include the action and deadline only if explicit."
    else:
        data = workspace(user)
        by_id = {m["id"]:m for m in data["emails"]}
        rows = [by_id[key] for key in data["briefing"]["highlights"][:6]]
        question = "Give me my daily briefing. Prioritize explicit deadlines and follow-ups in three short sentences."
    sources = [{
        "id": m["id"], "subject": m["subject"], "sender": m["sender"],
        "task": m.get("task"), "due": m.get("due_at"), "follow_up": m.get("follow_up_at"),
        "text": (m.get("body") or m.get("body_preview") or m.get("snippet") or "")[:4800 if options.email_id else 650],
    } for m in rows]
    if not sources:
        return {"answer": "No pending highlights.", "ids":[]}
    try:
        summary = answer(question, sources, options.model)
    except (OSError, RuntimeError, KeyError, ValueError, TypeError) as exc:
        raise HTTPException(503, "Local summary unavailable. Check the model in Settings.") from exc
    return {"answer": summary or "No supported summary. Review the sources.", "ids":[s["id"] for s in sources]}
