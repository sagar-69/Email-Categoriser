"""Authenticated, local review and productivity tools. No Gmail write operations."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from typing import Callable, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from api.auth_jwt import get_current_user
from config.settings import ActionLabel, DepartmentLabel, EmailTypeLabel, PriorityLabel
from data import workflows
from data.knowledge import attachment_metadata
from pipeline.workflow_hints import instant


class Job(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    company: str = Field(min_length=1, max_length=120)
    role: str = Field(default="", max_length=160)
    stage: Literal["Applied", "Shortlisted", "Assessment", "Interview", "Offer", "Rejected", "Withdrawn"]


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    starred: bool = False
    done: bool = False
    snooze_until: datetime | None = None
    due_at: datetime | None = None
    reminder_at: datetime | None = None
    follow_up_at: datetime | None = None
    task: str | None = Field(default=None, max_length=500)
    job: Job | None = None
    action_label: ActionLabel | None = None
    email_type_label: EmailTypeLabel | None = None
    priority_label: PriorityLabel | None = None
    dept_label: DepartmentLabel | None = None
    learn_sender: bool = False
    needs_review: bool = False

    @field_validator("priority_label", "dept_label", "email_type_label", "action_label")
    @classmethod
    def require_label(cls, value):
        if value is None:
            raise ValueError("Choose a label")
        return value

    @field_validator("snooze_until", "due_at", "follow_up_at", "reminder_at")
    @classmethod
    def normalize(cls, value):
        if value is None:
            return None
        if not 1970 <= value.year <= 9998:
            raise ValueError("Choose a supported date")
        return value.astimezone()


class RuleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    text: str = Field(min_length=1, max_length=300)
    preview: bool = True


def _ics_text(value: str) -> str:
    """Escape text fields and fold UTF-8 lines at whole-character boundaries."""
    clean = " ".join(value.split()).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    lines = ["SUMMARY:"]
    for char in clean:
        if len((lines[-1] + char).encode()) > 75:
            lines.append(" ")
        lines[-1] += char
    return "\r\n".join(lines)


def _utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _calendar(row: dict, google: bool):
    when = instant(row["due_at"]) or instant(row["follow_up_at"])
    if not when:
        raise HTTPException(422, "Set a due date or follow-up time first.")
    summary = row["task"] or row["subject"] or "Email reminder"
    start = _utc(when)
    end = _utc(when.astimezone(timezone.utc) + timedelta(minutes=30))
    if google:
        params = urlencode({"action": "TEMPLATE", "text": summary, "dates": f"{start}/{end}"})
        return {"url": f"https://calendar.google.com/calendar/render?{params}"}
    uid = sha256(f"{row['owner_email']}:{row['id']}".encode()).hexdigest()
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Inbox Intel//Tasks//EN",
        "BEGIN:VEVENT", f"UID:{uid[:40]}@inbox-intel.local", f"DTSTAMP:{_utc(datetime.now(timezone.utc))}",
        f"DTSTART:{start}", f"DTEND:{end}", _ics_text(summary),
    ]
    reminder = instant(row["reminder_at"])
    if reminder and reminder < when:
        lines.extend([
            "BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:Email reminder",
            f"TRIGGER;VALUE=DATE-TIME:{_utc(reminder)}", "END:VALARM",
        ])
    lines.extend(["END:VEVENT", "END:VCALENDAR", ""])
    return Response(
        "\r\n".join(lines), media_type="text/calendar",
        headers={"Content-Disposition": 'attachment; filename="inbox-reminder.ics"'},
    )


def create_router(resolve_owner: Callable) -> APIRouter:
    router = APIRouter(prefix="/api/workspace", tags=["Workspace"])

    def mailbox(owner_email: str | None = None, user: str = Depends(get_current_user)) -> str:
        owner = resolve_owner(user, owner_email)
        if not owner:
            raise HTTPException(403, "Choose an authorized account")
        return owner

    @router.get("")
    def read_workspace(owner: str = Depends(mailbox)):
        return workflows.workspace(owner, attachment_metadata(owner))

    @router.patch("/emails/{email_id}")
    def edit_email(email_id: str, edit: Edit, owner: str = Depends(mailbox)):
        changes = edit.model_dump(mode="json", exclude_unset=True, exclude={"learn_sender"})
        if not changes:
            raise HTTPException(422, "Select an email field to edit")
        try:
            workflows.patch(owner, email_id, changes, edit.learn_sender)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"ok": True}

    @router.post("/rules")
    def rule(request: RuleRequest, owner: str = Depends(mailbox)):
        try:
            return workflows.preview_or_create(owner, request.text, request.preview)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.delete("/rules/{rule_id}")
    def delete(rule_id: int, owner: str = Depends(mailbox)):
        if not workflows.delete_rule(owner, rule_id):
            raise HTTPException(404, "Rule not found")
        return {"ok": True}

    @router.get("/emails/{email_id}/calendar")
    def calendar(email_id: str, format: Literal["ics", "google"] = "ics", owner: str = Depends(mailbox)):
        row = next((r for r in workflows.workspace(owner)["emails"] if r["id"] == email_id), None)
        if not row:
            raise HTTPException(404, "Email not found")
        return _calendar(row, format == "google")

    return router
