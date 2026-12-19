"""Exercise the actual app with isolated SQLite, stub Gmail and no real sends."""
import base64
import sqlite3
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from api.auth_jwt import create_jwt_token
from api.server import app
from auth import gmail_auth
from data import store, mail_sync
from pipeline.nodes import parse_node

ME = "owner@example.test"
OTHER = "other@example.test"


@pytest.fixture()
def client(tmp_db):
    # No startup hooks: a web request must never launch a real mail worker here.
    return TestClient(app, headers={"Authorization": "Bearer " + create_jwt_token(ME)})


def test_owner_isolation_on_all_routes(client):
    for owner in (ME, OTHER):
        store.upsert_email(dict(id="same", owner_email=owner, subject=owner, is_read=0))
    assert client.get("/api/emails").json()["total"] == 1
    for resource in ("emails", "stats", "unread-count", "workspace"):
        assert client.get("/api/" + resource, params={"owner_email":OTHER}).status_code == 403
    assert client.post("/api/classify", json={"owner_email":OTHER}).status_code == 403
    assert client.delete("/api/auth/accounts/"+OTHER).status_code == 403
    assert client.patch("/api/emails/same/read").is_success
    assert not store.load_email_record("same", OTHER)["is_read"]
    assert store.load_email_record("same", ME)["is_read"] == 1
    assert not store.mark_as_read("same")
    assert client.post("/api/auth/token",params={"email":OTHER}).status_code == 404
    assert TestClient(app).get("/api/workspace").status_code == 401


def test_legacy_db_migration(tmp_path, monkeypatch):
    db = tmp_path / "legacy.db"
    monkeypatch.setattr(store, "DB_PATH", db)
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE emails(id TEXT PRIMARY KEY,subject TEXT, owner_email TEXT, is_read INTEGER)")
        con.execute("INSERT INTO emails VALUES ('a','old',?,1)", (ME,))
        con.execute("INSERT INTO emails VALUES ('b','unassigned',NULL,0)")
    store.init_db()
    store.init_db()
    store.upsert_email({"owner_email":OTHER, "id":"a", "subject":"different"})
    store.upsert_email({"owner_email":ME, "id":"a", "priority_label":"URGENT"})
    assert store.load_email_record("a", ME)["subject"] == "old"
    assert store.load_email_record("a", ME)["is_read"] == 1
    assert store.count_all() == 3
    assert store.count_all(ME) == 1


def test_oauth_handoff_consumed_once(client, monkeypatch):
    monkeypatch.delenv("INBOX_DESKTOP", raising=False)
    flow = object()
    monkeypatch.setattr(gmail_auth, "begin_login", lambda: ("https://accounts.google.com", "state", flow))
    complete = MagicMock(return_value={"email":ME})
    monkeypatch.setattr(gmail_auth, "handle_auth_callback", complete)
    response = client.post("/api/auth/login", json={}).json()
    ticket = {"ticket": response["ticket"]}
    assert client.post("/api/auth/session", json=ticket).json()["pending"]
    assert client.get("/api/auth/callback?state=stale&code=k").status_code == 400
    callback = client.get("/api/auth/callback?state=state&code=k")
    assert "token" not in callback.text and "location" not in callback.headers
    assert client.get("/api/auth/callback?state=state&code=k").status_code == 400
    complete.assert_called_once_with("k", flow)
    assert client.post("/api/auth/session", json=ticket).json()["email"] == ME
    assert client.post("/api/auth/session", json=ticket).status_code == 401


def gmail(fail=False):
    service = MagicMock()
    service.users().messages().list().execute.return_value = {"messages":[{"id":"a"},{"id":"b"}]}

    def batch(callback):
        def add(_, request_id):
            text = b"<style>no</style><p>Please confirm by tomorrow.</p><script>bad()</script>"
            msg = {"id":request_id, "threadId":"t", "internalDate":"1800000000000",
                   "labelIds":["SENT"] if request_id=="b" else ["INBOX","UNREAD"],
                   "payload":{"headers":[{"name":"From","value":"Ria <r@example.test>"},
                                         {"name":"To","value":ME}, {"name":"Subject","value":"Interview"}],
                              "parts":[{"parts":[{"mimeType":"text/html","body":{
                                  "data":base64.urlsafe_b64encode(text).decode()}}]}]}}
            callback(request_id, msg, RuntimeError() if fail else None)
        return MagicMock(add=add)
    service.new_batch_http_request.side_effect=batch
    return service


def test_import_read_sent_and_retry(client):
    service = gmail()
    with pytest.raises(RuntimeError):
        mail_sync.sync(ME,gmail(True))
    assert mail_sync.sync(ME,service) == 2
    assert mail_sync.sync(ME,service) == 0
    assert "after:" in service.users().messages().list.call_args.kwargs["q"]
    record = store.load_email_record("a", ME)
    assert record["body"] == "Please confirm by tomorrow."
    assert "confirm by tomorrow" in parse_node(record)["prompt"]
    assert store.load_email_record("b", ME)["is_sent"]
    assert client.get("/api/workspace").json()["briefing"]["unread"] == 1
    assert client.post("/api/search", json={"query":"confirm"}).json()["sources"]
    assert client.patch("/api/workspace/emails/a", json={"done":True,"task":"Write back"}).is_success
    assert mail_sync.sync(ME,service,history=True) == 0
    assert next(m for m in client.get("/api/workspace").json()["emails"] if m["id"]=="a")["done"]


def test_draft_never_sends(client,monkeypatch):
    from auth import gmail_compose
    save = MagicMock(return_value="draft-id")
    monkeypatch.setattr(gmail_compose,"gmail_create_draft",save)
    payload = {"to":"student@example.test", "subject":"Hello","body":"Welcome"}
    assert client.post("/api/drafts",json=payload).json() == {"id":"draft-id"}
    save.assert_called_once_with("", payload["to"], "Hello", "Welcome", ME)
    assert client.post("/api/drafts",json={**payload,"to":"x@a.com,b@b.com"}).status_code == 422
    assert not store.get_due_pending_sends()


def test_summaries_are_scoped_and_cited(client, monkeypatch):
    from pipeline import local_qa
    store.upsert_email({"id":"private","owner_email":OTHER,"subject":"Not mine"})
    store.upsert_email({"id":"own","owner_email":ME,"subject":"Confirm schedule",
                        "body":"Please confirm tomorrow.","action_label":"ACTION_REQUIRED"})
    model = MagicMock(return_value="Confirm the schedule [1].")
    monkeypatch.setattr(local_qa, "answer", model)
    assert client.post("/api/summary",json={"email_id":"private"}).status_code == 404
    for request in ({}, {"email_id":"own"}):
        response = client.post("/api/summary",json=request).json()
        assert response["ids"] == ["own"] and "[1]" in response["answer"]
        assert "Not mine" not in str(model.call_args)


def test_undo_and_two_workers_cannot_both_claim_a_draft(tmp_db):
    def queue():
        return store.enqueue_pending_send("mail","draft","initial","final",delay_seconds=-1,owner_email=ME)
    a = queue()
    assert store.cancel_pending_send(a, ME)
    assert not store.claim_pending_send(a)
    b = queue()
    assert store.claim_pending_send(b)
    assert not store.cancel_pending_send(b, ME)
    assert not store.claim_pending_send(b)
