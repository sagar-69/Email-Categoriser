"""Per-mailbox overlays. Gmail refreshes and reclassification never replace user edits."""
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from typing import Iterator
import json
import re
import sqlite3

from data import store
from pipeline import mail_rules as rules
from pipeline.workflow_hints import (
    clean_text, deadline, instant, job_hint, risk_signals, suggest_task, unsubscribe_url,
)

LABELS = ("priority_label", "action_label", "dept_label", "email_type_label")
_FIELDS = (
    "id", "thread_id", "owner_email", "sender", "sender_email", "subject", "received_at", "snippet",
    "body", "body_preview", "recipient", "is_read", "is_sent", "labels", "status", "reason", "classified_at",
    "hr_category", "hr_reasoning", "hr_confidence", "hr_matched_keywords", "classification_mode", *LABELS,
)


@contextmanager
def _connect(*, write: bool = False) -> Iterator[sqlite3.Connection]:
    with closing(store._conn()) as con, con:
        con.row_factory = sqlite3.Row
        con.execute("""CREATE TABLE IF NOT EXISTS workspace_edits (
            owner_email TEXT NOT NULL, id TEXT NOT NULL, changes TEXT NOT NULL,
            PRIMARY KEY (owner_email, id)
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS workspace_rules (
            owner_email TEXT NOT NULL, id INTEGER NOT NULL, text TEXT NOT NULL,
            rule TEXT NOT NULL, PRIMARY KEY (owner_email, id)
        )""")
        # Serialize read/modify/write to avoid losing changes from two clients.
        con.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield con


def _add_rule(con, owner, text, rule) -> int:
    new_id = con.execute(
        "SELECT coalesce(max(id), 0)+1 FROM workspace_rules WHERE owner_email=?", (owner,)
    ).fetchone()[0]
    con.execute("INSERT INTO workspace_rules VALUES (?,?,?,?)", (owner, new_id, text, json.dumps(rule)))
    return new_id


def patch(owner: str, email_id: str, changes: dict, learn_sender=False) -> None:
    with _connect(write=True) as con:
        row = con.execute("SELECT * FROM emails WHERE owner_email=? AND id=?", (owner, email_id)).fetchone()
        if row is None:
            raise LookupError("Email not found")
        edits = con.execute(
            "SELECT changes FROM workspace_edits WHERE owner_email=? AND id=?", (owner, email_id)
        ).fetchone()
        values = json.loads(edits["changes"]) if edits else {}
        values.update(changes)
        if any(field in changes for field in LABELS):
            values["needs_review"] = changes.get("needs_review", False)
        con.execute(
            "INSERT OR REPLACE INTO workspace_edits VALUES (?,?,?)", (owner, email_id, json.dumps(values))
        )
        if learn_sender:
            sender = (row["sender_email"] or "").strip().casefold()
            labels = {key: changes[key] for key in LABELS if key in changes}
            if not labels or not re.fullmatch(r"[^\s@]+@[^\s@]+", sender) or _sent(dict(row), owner):
                raise ValueError("Select a label for an incoming email with a known sender.")
            rule = {"field": "sender_email", "pattern": sender, "action": labels}
            _add_rule(con, owner, f"From {sender} → {', '.join(labels.values())}", rule)


def preview_or_create(owner: str, text: str, preview: bool) -> dict:
    rule = rules.parse_rule(text)
    with _connect(write=not preview) as con:
        rows = con.execute(
            "SELECT id,subject,sender_email,is_sent FROM emails WHERE owner_email=?", (owner,)
        )
        ids = [r["id"] for r in map(dict, rows) if not _sent(r, owner) and rules.matches(rule, r)]
        rule_id = None if preview else _add_rule(con, owner, text, rule)
    return {"id": rule_id, "text": text, "matches": ids, "action": rule["action"]}


def delete_rule(owner: str, rule_id: int) -> bool:
    with _connect(write=True) as con:
        return con.execute(
            "DELETE FROM workspace_rules WHERE owner_email=? AND id=?", (owner, rule_id)
        ).rowcount == 1


def _sent(row: dict, owner: str) -> bool:
    return bool(row.get("is_sent") or (row.get("sender_email") or "").casefold() == owner.casefold())


def _time(row: dict) -> float:
    received = instant(row.get("received_at"))
    return received.timestamp() if received else float("-inf")


def _thread(row: dict):
    return ("thread", row["thread_id"]) if row.get("thread_id") else ("email", row["id"])


def _annotate(raw: dict, preferences: list[dict], latest: bool, now: datetime, attachments: list) -> dict:
    row = {field: raw.get(field) for field in _FIELDS}
    row["is_sent"] = _sent(raw, row["owner_email"])
    try:
        labels = json.loads(row["labels"] or "[]")
    except ValueError:
        labels = []
    row["labels"] = labels if isinstance(labels, list) else []
    sent = row["is_sent"]
    subject = row["subject"] or ""
    body = clean_text(row)
    text = f"{subject}. {body}"
    received = instant(row["received_at"])
    applied = {}
    for rule in preferences:
        if rules.matches(rule, row):
            applied.update(rule["action"])
    edits = json.loads(raw["changes"] or "{}")
    # Explicit user corrections override automation, which overrides model labels.
    row.update(applied)
    row.update(edits)
    warnings = [] if sent else risk_signals(text, row["sender_email"] or "")
    row.update({
        "reviewed": edits.get("needs_review") is False,
        "corrected": any(key in edits and edits[key] != raw.get(key) for key in LABELS),
        "starred": row.get("starred", "STARRED" in row["labels"]),
        "done": row.get("done", False), "snooze_until": row.get("snooze_until"),
        "latest_in_thread": latest,
        "warnings": warnings,
        "unsubscribe_url": None if warnings or sent else unsubscribe_url(raw.get("unsubscribe_header") or ""),
        "attachments": attachments,
        "needs_review": row.get("needs_review", not sent and (
            row["status"] != "classified" or not row["action_label"] or not row["priority_label"]
        )),
    })
    if "job" not in edits:
        row["job"] = None if sent else job_hint(subject, row["sender"] or row["sender_email"] or "", body)
    if "due_at" not in edits:
        row["due_at"] = deadline(text, received) if not sent else None
    if "task" not in edits:
        manual_fyi = edits.get("action_label", applied.get("action_label")) in ("REFERENCE", "FYI")
        row["task"] = None if sent or not latest or manual_fyi else suggest_task(
            subject, body, row["action_label"], row["due_at"]
        )
    if "follow_up_at" not in edits:
        wants_reply = row["action_label"] == "AWAITING_REPLY" or (
            sent and (("?" in body) or re.search(
                r"\b(?:please|following up|looking forward|application for|could you)\b", text, re.I
            ))
        )
        row["follow_up_at"] = (
            (received + timedelta(days=5)).isoformat() if latest and wants_reply and received else None
        )
    if "reminder_at" not in edits:
        row["reminder_at"] = (
            rules.reminder(row["due_at"], applied["remind_hours"])
            if latest and "remind_hours" in applied else None
        )
    snoozed = instant(row["snooze_until"])
    row["snoozed"] = bool(snoozed and snoozed > now)
    return row


def _briefing(rows: list[dict], now: datetime) -> dict:
    active = [r for r in rows if not r["done"] and not r["snoozed"]]
    inbox = [r for r in active if not r["is_sent"]]
    # Include tasks the user kept explicitly on older messages.
    tasks = [r for r in active if r["task"] or (
        not r["is_sent"] and r["latest_in_thread"] and r["action_label"] == "ACTION_REQUIRED"
    )]
    due = [(r["id"], instant(r["due_at"])) for r in tasks if r["due_at"]]
    today = [key for key, d in due if d and d.date() == now.date()]
    overdue = [key for key, d in due if d and d < now]
    waiting = [r for r in active if r["follow_up_at"]]
    follow_ups = [r["id"] for r in waiting if (instant(r["follow_up_at"]) or now) <= now]
    urgent = [r["id"] for r in inbox if r["latest_in_thread"] and r["priority_label"] == "URGENT"]
    highlights = [*overdue, *today, *urgent, *follow_ups, *(r["id"] for r in tasks)]
    return {
        "total": len(inbox),
        "unread": sum(not r["is_read"] for r in inbox),
        "urgent": len(urgent),
        "action_required": len(tasks),
        "waiting": len(waiting),
        "due_today": len(today),
        "overdue": len(overdue),
        "follow_ups": len(follow_ups),
        "needs_review": sum(bool(r["needs_review"]) for r in inbox),
        "highlights": list(dict.fromkeys(highlights))[:10],
    }


def workspace(owner: str, attachments: dict | None = None, now: datetime | None = None) -> dict:
    with _connect() as con:
        rows = [dict(r) for r in con.execute(
            """SELECT e.*, w.changes FROM emails e LEFT JOIN workspace_edits w
               ON e.owner_email=w.owner_email AND e.id=w.id WHERE e.owner_email=?""", (owner,)
        )]
        preferences = [{"id": r["id"], "text": r["text"], **json.loads(r["rule"])}
                       for r in con.execute("SELECT * FROM workspace_rules WHERE owner_email=? ORDER BY id", (owner,))]
    now = now or datetime.now().astimezone()
    rows.sort(key=_time, reverse=True)
    seen, emails = set(), []
    for raw in rows:
        thread = _thread(raw)
        emails.append(_annotate(raw, preferences, thread not in seen, now, (attachments or {}).get(raw["id"], [])))
        seen.add(thread)
    return {"emails": emails, "rules": preferences, "briefing": _briefing(emails, now)}
