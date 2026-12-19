"""
FastAPI server that exposes the SQLite email database as a REST API.

Runs on port 8000 alongside the existing Streamlit dashboard (8501)
and the React dashboard dev server (5173).

Security features:
  - JWT authentication on protected routes
  - Rate limiting on /api/classify (10-second cooldown)
  - CORS restricted to localhost dev servers
  - Request logging middleware

Performance features:
  - Pagination support on /api/emails via limit & offset params
"""

import asyncio
from contextlib import asynccontextmanager, suppress
import sys
import time
from pathlib import Path
from typing import Optional

# Add project root to sys.path so we can import our modules
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from fastapi import FastAPI, Query, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
import os
import secrets
import threading
from pydantic import BaseModel
from data.store import (
    load_all, get_stats, init_db, load_hr_emails, get_hr_stats,
    mark_as_read, get_unread_count, count_all,
)
from api.auth_jwt import create_jwt_token, get_current_user
from api.middleware import RequestLoggingMiddleware
from api.reply import router as reply_router

@asynccontextmanager
async def lifespan(app: FastAPI):
    from pipeline.send_worker import pending_send_worker
    init_db()
    worker = asyncio.create_task(pending_send_worker())
    try:
        yield
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker


app = FastAPI(title="Inbox Intel API", version="3.0.0", lifespan=lifespan)

# ── Middleware ────────────────────────────────────────────────────────────────

# Request logging (must be added BEFORE CORS so it wraps everything)
app.add_middleware(RequestLoggingMiddleware)

# Allow the React dev server (port 5173) to call us
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "https://localhost:5173",
        "https://127.0.0.1:5173",
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Include routers ──────────────────────────────────────────────────────────
app.include_router(reply_router)


def resolve_owner(user: str, requested: str | None = None) -> str:
    if requested is not None and requested != user:
        raise HTTPException(403, "Account does not match your sign-in.")
    return user


from api.workflows import create_router
from api.inbox import router as inbox_router
app.include_router(create_router(resolve_owner))
app.include_router(inbox_router)


# OAuth state travels through Google. A separate private handoff token stays in
# the initiating tab or desktop window and is consumed exactly once.
_pending = {}
_lock = threading.Lock()


class LoginCheck(BaseModel):
    ticket: str


class LoginRequest(BaseModel):
    remember: bool = False


@app.post("/api/auth/login")
def login(options: LoginRequest):
    from auth.gmail_auth import begin_login
    try:
        url, state, flow = begin_login()
    except FileNotFoundError as exc:
        raise HTTPException(503, str(exc)) from exc
    ticket = secrets.token_urlsafe(32)
    with _lock:
        for key in list(_pending):
            if _pending[key]["expires"] < time.monotonic():
                del _pending[key]
        if len(_pending) >= 20:
            raise HTTPException(429, "Too many sign-in attempts. Try again in five minutes.")
        _pending[ticket] = dict(expires=time.monotonic()+300, state=state, flow=flow, remember=options.remember)
    if os.getenv("INBOX_DESKTOP") == "1":
        import webbrowser
        if not webbrowser.open(url):
            raise HTTPException(500, "Could not start your default browser.")
        url = None
    return {"url": url, "ticket": ticket}


@app.get("/api/auth/callback", response_class=PlainTextResponse)
def callback(state: str, code: str = "", error: str = ""):
    from auth.gmail_auth import handle_auth_callback
    with _lock:
        item = next((v for v in _pending.values() if v.get("state") == state), None)
        if not item or item["expires"] < time.monotonic():
            raise HTTPException(400, "Invalid or expired sign-in.")
        del item["state"]
        flow = item.pop("flow")
    try:
        if not code or error:
            raise ValueError("Cancelled")
        account = handle_auth_callback(code, flow)
        if os.getenv("INBOX_DESKTOP") == "1":
            from auth.gmail_auth import _save_meta
            _save_meta(account["email"], {**account, "remember": item["remember"]})
        result = {**account, "token": create_jwt_token(account["email"])}
    except Exception:
        result = {"error": "Sign-in failed or was cancelled. Check your OAuth configuration."}
    with _lock:
        item["result"] = result
    return result.get("error", "Signed in. Return to Inbox Intel and close this tab.")


@app.post("/api/auth/session")
def session(check: LoginCheck):
    with _lock:
        item = _pending.get(check.ticket)
        if not item or item["expires"] < time.monotonic():
            raise HTTPException(401, "Sign-in expired.")
        if "result" not in item:
            return {"pending": True}
        return _pending.pop(check.ticket)["result"]


@app.post("/api/auth/logout")
def logout(user: str = Depends(get_current_user)):
    from auth.gmail_auth import _load_meta, _save_meta
    if os.getenv("INBOX_DESKTOP") == "1":
        meta = _load_meta(user)
        if meta.get("remember"):
            _save_meta(user, {**meta, "remember": False})
    return {"ok": True}


@app.get("/api/auth/accounts")
def accounts(user: str = Depends(get_current_user)):
    return {"accounts": [{"email": user}]}


@app.delete("/api/auth/accounts/{email}")
def disconnect(email: str, user: str = Depends(get_current_user)):
    from auth.gmail_auth import remove_account
    remove_account(resolve_owner(user, email))
    return {"status": "ok"}


# ── Public Endpoints ─────────────────────────────────────────────────────────

@app.get("/api/health")
def health():
    return {"status": "ok"}


# ── Models Endpoint ──────────────────────────────────────────────────────────

@app.get("/api/models")
def list_models(_user: str = Depends(get_current_user)):
    """
    List available Ollama models by proxying to the local Ollama API.
    Returns the model names and their sizes.
    """
    import requests
    from config.settings import OLLAMA_BASE_URL, OLLAMA_MODEL
    try:
        resp = requests.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=5)
        resp.raise_for_status()
        data = resp.json()
        models = []
        for m in data.get("models", []):
            models.append({
                "name": m.get("name", ""),
                "size": m.get("size", 0),
                "modified_at": m.get("modified_at", ""),
                "digest": m.get("digest", "")[:12],
            })
        return {
            "models": models,
            "current": OLLAMA_MODEL,
        }
    except requests.ConnectionError:
        raise HTTPException(
            status_code=503,
            detail="Cannot connect to Ollama. Is it running? (ollama serve)",
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ── Protected Data Endpoints ─────────────────────────────────────────────────

@app.get("/api/emails")
def list_emails(
    mode: Optional[str] = Query(None),
    owner_email: Optional[str] = Query(None),
    limit: Optional[int] = Query(None, ge=1, le=500),
    offset: int = Query(0, ge=0),
    _user: str = Depends(get_current_user),
):
    owner_email = resolve_owner(_user, owner_email)
    """
    Return classified emails as a list of dicts.
    Use ?mode=hr for HR emails.
    Use ?limit=50&offset=0 for pagination.
    """
    if mode == "hr":
        df = load_hr_emails(owner_email=owner_email, limit=limit, offset=offset)
    else:
        df = load_all(owner_email=owner_email, limit=limit, offset=offset)
    # Replace NaN with None for JSON serialization
    df = df.astype(object).where(df.notnull(), None)
    total = count_all(owner_email=owner_email, mode=mode)
    return {
        "data": df.to_dict(orient="records"),
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@app.get("/api/stats")
def stats(
    mode: Optional[str] = Query(None),
    owner_email: Optional[str] = Query(None),
    _user: str = Depends(get_current_user),
):
    owner_email = resolve_owner(_user, owner_email)
    """Return aggregated label counts. Use ?mode=hr for HR stats."""
    if mode == "hr":
        return get_hr_stats(owner_email=owner_email)
    return get_stats(owner_email=owner_email)


@app.get("/api/unread-count")
def unread_count(
    mode: Optional[str] = Query(None),
    owner_email: Optional[str] = Query(None),
    _user: str = Depends(get_current_user),
):
    owner_email = resolve_owner(_user, owner_email)
    """Return the number of unread emails, optionally filtered by mode and owner."""
    return {
        "total": get_unread_count(owner_email=owner_email),
        "standard": get_unread_count("standard", owner_email=owner_email),
        "hr": get_unread_count("hr", owner_email=owner_email),
    }


@app.patch("/api/emails/{email_id}/read")
def mark_email_read(email_id: str, _user: str = Depends(get_current_user)):
    """Mark a single email as read."""
    updated = mark_as_read(email_id, _user)
    if not updated:
        raise HTTPException(status_code=404, detail="Email not found")
    return {"status": "ok", "id": email_id}


class ClassifyRequest(BaseModel):
    mode: str = "standard"
    reclassify_all: bool = False
    owner_email: str | None = None
    model_name: str | None = None


# ── Rate-limited classify endpoint ───────────────────────────────────────────
_last_classify_time: float = 0
_CLASSIFY_COOLDOWN: int = 10  # seconds


@app.post("/api/classify")
def classify(req: ClassifyRequest = ClassifyRequest(), _user: str = Depends(get_current_user)):
    """
    Trigger the classification pipeline to fetch and classify new emails.
    Rate-limited to one request per 10 seconds to protect the local Ollama instance.
    """
    if req.mode not in {"standard", "hr"}:
        raise HTTPException(status_code=400, detail="mode must be 'standard' or 'hr'.")

    req.owner_email = resolve_owner(_user, req.owner_email)
    global _last_classify_time
    now = time.time()
    if now - _last_classify_time < _CLASSIFY_COOLDOWN:
        remaining = int(_CLASSIFY_COOLDOWN - (now - _last_classify_time))
        raise HTTPException(
            status_code=429,
            detail=f"Please wait {remaining} seconds before classifying again.",
        )
    _last_classify_time = now

    from scripts.run import run_classification
    try:
        run_classification(
            mode=req.mode,
            reclassify_all=req.reclassify_all,
            owner_email=req.owner_email,
            model_name=req.model_name,
        )
        return {"status": "success", "message": f"Classification complete (mode: {req.mode})."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
