"""End-to-end checks use an isolated SQLite file and dependency-overridden auth."""
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from api.auth_jwt import get_current_user
from api.workflows import create_router
from data import store, workflows

OWNER = "person@example.org"
OTHER = "another@example.org"
BASE = "/api/workspace"
NOW = datetime(2026, 12, 17, 9).astimezone()


def seed(email_id="mail", owner=OWNER, **changes):
    row = {
        "owner_email": owner, "id": email_id, "subject": "Interview invitation",
        "sender": "Orbit Careers", "sender_email": "jobs@orbit.test",
        "received_at": NOW.isoformat(), "body": "Please confirm by tomorrow at 5 pm.",
        "is_sent": 0, "action_label": "ACTION_REQUIRED", "priority_label": "STANDARD",
        "unsubscribe_header": "<https://example.org/leave>", "labels": '["INBOX", "STARRED"]',
    }
    store.upsert_email({**row, **changes})


@pytest.fixture
def client(tmp_db):
    app = FastAPI()

    def resolve(user, requested):
        if requested and requested != user:
            raise HTTPException(403, "Unauthorized account")
        return user

    app.include_router(create_router(resolve))
    app.dependency_overrides[get_current_user] = lambda: OWNER
    with TestClient(app) as client:
        yield client


def test_workspace_and_edits_survive_reclassify(client):
    seed()
    first = client.get(BASE).json()
    row, = first["emails"]
    assert row["task"] == "Please confirm by tomorrow at 5 pm."
    assert row["job"]["stage"] == "Interview"
    assert row["starred"] and row["unsubscribe_url"] and not row["needs_review"]
    assert "unsubscribe_header" not in row
    assert first["briefing"]["highlights"] == ["mail"]
    edits = {"done": True, "starred": False, "task": None, "priority_label": "URGENT",
             "job": {"company": "Orbit", "stage": "Offer", "role": "SDE"}}
    assert client.patch(BASE + "/emails/mail", json=edits).is_success
    seed(priority_label="STANDARD")
    latest = client.get(BASE).json()
    assert latest["briefing"]["total"] == 0
    assert all(latest["emails"][0][k] == v for k, v in edits.items())


def test_owner_isolation_and_validation(client):
    seed()
    seed(owner=OTHER, subject="Private")
    seed("hidden", owner=OTHER)
    assert client.get(BASE + "?owner_email=" + OTHER).status_code == 403
    assert client.patch(BASE + "/emails/hidden", json={"done": True}).status_code == 404
    assert client.get(BASE + "/emails/hidden/calendar").status_code == 404
    for invalid in ({"action_label": "invalid"}, {"priority_label": None}, {"owner_email": OTHER},
                    {"job": {"company": "Example", "stage": "bad stage"}}, {"due_at": "bad date"}):
        assert client.patch(BASE + "/emails/mail", json=invalid).status_code == 422
    assert client.patch(BASE + "/emails/mail", json={"done": True}).is_success
    assert workflows.workspace(OTHER)["briefing"]["total"] == 2
    assert len(client.get(BASE).json()["emails"]) == 1


def test_preview_automation_and_removal(client):
    seed()
    seed("new", sender_email="hello@notorbit.test")
    seed("sent", is_sent=True)
    request = {"text": "From @orbit.test mark urgent and remind me one day before"}
    assert client.post(BASE + "/rules", json=request).json()["matches"] == ["mail"]
    assert client.get(BASE).json()["rules"] == []
    response = client.post(BASE + "/rules", json={**request, "preview": False}).json()
    row = next(r for r in client.get(BASE).json()["emails"] if r["id"] == "mail")
    assert row["priority_label"] == "URGENT"
    assert datetime.fromisoformat(row["reminder_at"]).date() == NOW.date()
    assert not workflows.delete_rule(OTHER, response["id"])
    assert client.delete(BASE + "/rules/" + str(response["id"])).is_success
    assert client.get(BASE).json()["briefing"]["urgent"] == 0


def test_sender_learning_and_review_queue(client):
    seed(status="failed")
    assert client.get(BASE).json()["briefing"]["needs_review"] == 1
    assert client.patch(BASE + "/emails/mail", json={"priority_label": "URGENT", "learn_sender": True}).is_success
    seed("new")
    seed("new", owner=OTHER)
    summary = client.get(BASE).json()["briefing"]
    assert summary["urgent"] == 2
    assert summary["needs_review"] == 0
    assert workflows.workspace(OTHER)["briefing"]["urgent"] == 0


def test_follow_up_closes_on_reply_and_snooze_expires(tmp_db):
    seed(thread_id="t", is_sent=True, recipient="Mira <mira@example.org>", body="Could you confirm?")
    later = NOW + timedelta(days=7)
    assert workflows.workspace(OWNER, now=later)["briefing"]["follow_ups"] == 1
    seed("reply", thread_id="t", received_at=later.isoformat())
    assert workflows.workspace(OWNER, now=later)["briefing"]["follow_ups"] == 0
    workflows.patch(OWNER, "reply", {"snooze_until": (later + timedelta(minutes=5)).isoformat()})
    assert workflows.workspace(OWNER, now=later)["briefing"]["action_required"] == 0
    assert workflows.workspace(OWNER, now=later + timedelta(days=1))["briefing"]["action_required"] == 1
    workflows.patch(OWNER, "mail", {"task": "Review previous offer"})
    latest = workflows.workspace(OWNER, now=later)
    assert latest["emails"][1]["recipient"] == "Mira <mira@example.org>"
    assert latest["briefing"]["highlights"] == ["mail"]


def test_scam_suppresses_unsubscribe(client):
    seed(body="Please provide the OTP.")
    row, = client.get(BASE).json()["emails"]
    assert row["warnings"] and not row["unsubscribe_url"]


def test_calendar_escaping_and_link(client):
    seed(subject="Hello", body="")
    url = BASE + "/emails/mail/calendar"
    assert client.get(url).status_code == 422
    task = "Follow up, next week;\r\nEND:VEVENT " + "é" * 55
    edit = {"task": task, "due_at": "2026-07-13T16:00:00+05:30", "reminder_at": "2026-07-13T15:00:00+05:30"}
    assert client.patch(BASE + "/emails/mail", json=edit).is_success
    event = client.get(url)
    assert "text/calendar" in event.headers["content-type"]
    assert "DTSTART:20260713T103000Z" in event.text
    assert "TRIGGER;VALUE=DATE-TIME:20260713T093000Z" in event.text
    lines = event.content.split(b"\r\n")
    assert lines.count(b"END:VEVENT") == 1
    assert all(len(line) <= 75 for line in lines)
    google = urlsplit(client.get(url + "?format=google").json()["url"])
    assert google.hostname == "calendar.google.com"
    assert parse_qs(google.query)["text"] == [task]
