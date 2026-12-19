"""Inbox Intel desktop sidecar. The only public endpoint is the OAuth callback."""
from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import socket
import sys
import tempfile
import threading
import time
from typing import Callable

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import uvicorn


class Notification(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(max_length=500)


def mount_desktop(
    app: FastAPI,
    origin: str,
    dist: Path,
    emit: Callable[[dict], None],
    data: Path,
) -> str:
    """Guard FastAPI and the embedded Vite build with a per-launch session."""
    bootstrap = f"/desktop/start/{secrets.token_urlsafe(32)}"
    cookie = f"inbox_{secrets.token_hex(10)}"
    session = secrets.token_urlsafe(32)
    claimed = False
    preferences = data / "desktop-preferences.json"

    @app.middleware("http")
    async def desktop_guard(request: Request, call_next):
        nonlocal claimed
        headers = request.headers
        path = request.url.path
        if "http://" + headers.get("host", "") != origin:
            return PlainTextResponse("Invalid host", 400)
        if request.method == "GET" and path == bootstrap and not claimed:
            claimed = True
            response = FileResponse(dist / "index.html")
            response.set_cookie(cookie, session, httponly=True, samesite="strict")
        else:
            if not (request.method == "GET" and path == "/api/auth/callback"):
                # Other loopback ports count as same-site. Check the origin as
                # well as the cookie and do not trust the browser's CORS policy.
                if (headers.get("origin", origin) != origin
                    or headers.get("sec-fetch-site") in {"cross-site", "same-site"}
                    or not secrets.compare_digest(
                        request.cookies.get(cookie, "").encode(), session.encode()
                    )):
                    return PlainTextResponse("Open Inbox Intel from the desktop app.", 403)
            response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
            "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        )
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.post("/api/desktop/notify", status_code=202)
    def notify(notification: Notification):
        emit({"type": "notify", "title": notification.title, "body": notification.body})
        return {"queued": True}

    @app.get("/api/desktop/resume")
    def resume():
        from auth import gmail_auth
        from api.auth_jwt import create_jwt_token

        accounts = []
        for account in gmail_auth.list_authenticated_accounts():
            email = account["email"]
            try:
                if gmail_auth._load_meta(email).get("remember") is not True:
                    continue
                token_file = gmail_auth._token_path_for(email)
                if token_file.read_bytes() != b"keyring:inbox-intel":
                    continue
                # A stale marker file alone must not restore an account.
                if not gmail_auth._load_token_file(token_file):
                    continue
            except Exception:
                # A locked keychain or removed account requires sign-in.
                continue
            accounts.append({
                "email": email, "name": account.get("name", ""),
                "token": create_jwt_token(email),
            })
        return {"accounts": accounts}

    @app.get("/api/desktop/preferences")
    def get_preferences():
        try:
            value = json.loads(preferences.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            return {}
        return value if isinstance(value, dict) else {}

    @app.post("/api/desktop/preferences")
    async def set_preferences(request: Request):
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > 16_384:
                raise HTTPException(413, "Preferences cannot exceed 16 KiB.")
            raw.extend(chunk)
        try:
            value = json.loads(raw.decode())
            if not isinstance(value, dict):
                raise ValueError
            payload = json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
        except (ValueError, RecursionError):
            raise HTTPException(422, "Expected a JSON object.") from None
        with tempfile.NamedTemporaryFile(dir=data, delete=False) as temp:
            temp.write(payload)
        os.replace(temp.name, preferences)
        return value

    app.mount("/", StaticFiles(directory=dist, html=True), name="dashboard")
    return origin + bootstrap


def main() -> None:
    # Reserve stdout for the private native bridge. User-controlled log fields
    # and library print() calls must never be interpreted as shell instructions.
    pipe = sys.stdout
    sys.stdout = sys.stderr

    def emit(event: dict) -> None:
        print(json.dumps(event), file=pipe, flush=True)

    data = Path(os.environ.get("INBOX_DATA_DIR", "~/.inbox-intel")).expanduser().resolve()
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chdir(data)
    from dotenv import load_dotenv

    load_dotenv(data / ".env")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        origin = f"http://127.0.0.1:{sock.getsockname()[1]}"
        os.environ.update(
            INBOX_DESKTOP="1", INBOX_DESKTOP_ORIGIN=origin, INBOX_DATA_DIR=str(data)
        )
        for variable, name in (
            ("DB_PATH", "emails.db"),
            ("TOKENS_DIR", "tokens"),
            ("TOKEN_PATH", "token.json"),
            ("CREDENTIALS_PATH", "credentials.json"),
        ):
            os.environ.setdefault(variable, str(data / name))
        from api.server import app

        if "--check-components" in sys.argv:
            # Exercise optional, lazily imported code in the actual package.
            # No Google requests, mail credentials or inference are needed.
            from googleapiclient.discovery_cache import get_static_doc
            from pipeline.graph import email_graph, hr_email_graph
            from pipeline.reply_service import generate_reply
            from pypdf import PdfReader
            from data.store import _conn
            if not get_static_doc("gmail", "v1"):
                raise RuntimeError("Missing offline Gmail discovery data")
            with _conn() as conn:
                conn.execute("CREATE VIRTUAL TABLE temp.check_fts USING fts5(text)")
            emit({"type": "verified"})
            return

        assets = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1] / "react-dashboard"))
        url = mount_desktop(app, origin, assets / "dist", emit, data)
        server = uvicorn.Server(uvicorn.Config(
            app, access_log=False, log_level="warning", proxy_headers=False,
            timeout_graceful_shutdown=3, ws="none",
        ))

        def supervise() -> None:
            while not server.started:
                time.sleep(0.05)
            emit({"type": "ready", "url": url})
            # The pipe closes even when the native process crashes.
            sys.stdin.buffer.read(1)
            server.should_exit = True

        threading.Thread(target=supervise, daemon=True).start()
        server.run(sockets=[sock])


if __name__ == "__main__":
    main()
