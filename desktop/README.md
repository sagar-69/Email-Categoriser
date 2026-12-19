# Inbox Intel desktop

The Tauri shell starts a bundled FastAPI executable on a random loopback port. The sidecar serves the Vite build and API together. Gmail sign-in goes through the system browser. The desktop client needs a Google **Desktop app** OAuth client and a running local Ollama service for AI features. No Gmail client secrets or downloaded models are bundled.

## Use an existing build on macOS

Open the local `Inbox Intel.app` or drag it into Applications from the disk image. A locally built application is for the machine and architecture it was built on. Distribution to other machines requires code signing and notarization.

1. Save your Google Desktop OAuth client JSON as `~/.inbox-intel/credentials.json`. Use a project with the Gmail API enabled and an approved test user while in testing.
2. Configure model settings in `~/.inbox-intel/.env` if needed. Start Ollama with the selected model installed.
3. Open Inbox Intel and sign in. Return to the desktop app after the browser confirms the login. The first keychain operation may request OS permission.
4. Use **Cmd/Ctrl + Shift + I** to show the app and open quick actions. Close hides the window. Use the tray menu to show it, opt into **Launch at login**, or **Quit Inbox Intel**. Closing the window keeps the process running. System shortcut conflicts and notification settings can affect these features.

Database, tokens and configuration use `~/.inbox-intel` by default. An existing local installation can share these files. Back up important data before upgrading, and avoid running two copies on the same profile. Use `INBOX_DATA_DIR` for a separate profile. Explicit path overrides such as `DB_PATH` take precedence.

## Build from source

Install Python 3.12, Node.js, npm, Rust stable (Cargo on PATH), and the [Tauri platform prerequisites](https://v2.tauri.app/start/prerequisites/). Use a clean virtual environment to avoid bundling unrelated dependencies. From the repository root on macOS or Linux, run

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt 'pyinstaller>=6.12,<7'
npm --prefix react-dashboard ci
npm --prefix desktop ci
npm --prefix desktop run dev
```

On Windows use `.venv\Scripts\python.exe` for Python commands. The dev command rebuilds the frontend and starts the source backend. Restart it to pick up frontend changes. For rapid frontend iteration, use the standalone web workflow.

For a release on the host architecture run

```sh
npm --prefix desktop run build -- --ci
```

The build compiles React, packages Python using PyInstaller, and creates native bundles under `src-tauri/target/release/bundle`. On macOS select only the application with `--bundles app`. Build Windows and Linux releases on their respective operating systems. The native build does not provision certificates, register a Google OAuth client, sign into Gmail, or enable updates or startup automatically.

## Verify

```sh
.venv/bin/python -m pytest tests/test_desktop.py
cargo test --manifest-path src-tauri/Cargo.toml --locked --release
npm --prefix react-dashboard run build
.venv/bin/python desktop/smoke.py
.venv/bin/python desktop/smoke.py "src-tauri/target/release/bundle/macos/Inbox Intel.app/Contents/MacOS/inbox-backend"
```

The smoke test uses a fresh temporary home and profile, checks the private desktop handshake and assets, verifies that the mail API still requires authentication, exercises the notification pipe without showing a notification, and closes the backend through its stdin pipe. It never signs in or fetches real mail. A live end-to-end test still requires Gmail consent and an installed model.

## Runtime boundaries

Only the OAuth callback is public on the loopback server. A single-use startup URL exchanged over a pipe sets a random HttpOnly cookie. Other requests must include that cookie and pass host and origin checks. The shell never grants the served UI access to native commands. External HTTPS links open in the system browser. The backend is restarted once after an unexpected exit. Select Quit in the tray to shut down the app and its private server.
