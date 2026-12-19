"""Sidecar tests use an isolated dashboard and never import the live mail API."""
from urllib.parse import urlsplit

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from desktop.backend import mount_desktop


ORIGIN = "http://127.0.0.1:42001"


@pytest.fixture()
def sidecar(tmp_path):
    app = FastAPI()
    index = "<main>Inbox</main>"
    (tmp_path / "index.html").write_text(index, encoding="utf-8")

    @app.get("/api/auth/callback")
    def callback():
        return {"ok": True}

    messages = []
    start = mount_desktop(app, ORIGIN, tmp_path, messages.append, tmp_path)
    with TestClient(app, base_url=ORIGIN) as client:
        yield client, urlsplit(start).path, messages


def test_bootstrap_is_one_time_and_does_not_grant_cross_site_access(sidecar):
    client, start, _ = sidecar
    assert client.get("/").status_code == 403
    assert client.get(start, headers={"Host": "example.org"}).status_code == 400
    response = client.get(start)
    assert response.text == "<main>Inbox</main>"
    assert "HttpOnly" in response.headers["set-cookie"]
    assert "samesite=strict" in response.headers["set-cookie"].lower()
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert response.headers["cache-control"] == "no-store"
    assert client.get("/").status_code == 200
    assert client.get("/", headers={"Origin": "https://example.org"}).status_code == 403
    assert client.get("/", headers={"Sec-Fetch-Site": "same-site"}).status_code == 403
    client.cookies.clear()
    assert client.get(start).status_code == 403


def test_only_oauth_callback_is_public(sidecar):
    client, _, _ = sidecar
    assert client.get("/api/auth/callback?code=test").status_code == 200
    assert client.post("/api/auth/callback").status_code == 403
    assert client.get("/api/auth/accounts").status_code == 403
    assert client.get("/api/auth/login").status_code == 403
    assert client.get("/api/auth/callback/").status_code == 403


def test_notifications_require_desktop_session_and_validate_payload(sidecar):
    client, start, messages = sidecar
    endpoint = "/api/desktop/notify"
    payload = {"title": "One task due", "body": "Review the request."}
    assert client.post(endpoint, json=payload).status_code == 403
    client.get(start)
    assert client.post(endpoint, json={**payload, "title": ""}).status_code == 422
    assert client.post(endpoint, json=payload, headers={"Origin": ORIGIN}).status_code == 202
    assert messages == [{"type": "notify", **payload}]


def test_preferences_private_and_bounded(sidecar):
    client, start, _ = sidecar
    url = "/api/desktop/preferences"
    assert client.get(url).status_code == 403
    client.get(start)
    assert client.get(url).json() == {}
    assert client.post(url, json={"theme":"dark"}).is_success
    assert client.post(url, json={"long":"a" * 16384}).status_code == 413
    assert client.post(url, json=[]).status_code == 422
    assert client.get(url).json() == {"theme":"dark"}
