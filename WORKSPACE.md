# Inbox Intel workspace

![Inbox and briefing with sample mail](screenshots/workspace.png)

## Try the app

Use **Try the demo inbox** to explore generated examples. Demo actions are temporary and never sync with Gmail. **⌘ K** or **Ctrl K** opens quick actions. Drag the divider to resize the list. The sidebar scrolls to more collections. On narrow screens the bottom bar opens Inbox, Today, Compose, Tasks and Jobs. Tap the top left button for the rest.

For macOS, see the [desktop setup and build guide](desktop/README.md). The installed app launches its own local API. Use the application menu or tray to quit. Hiding the window keeps the process available for reminders. Remembering a desktop login is optional and requires the system keychain.

For web development use Python 3.12 and Node 22 or newer. From the repository root run

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm --prefix react-dashboard ci
.venv/bin/python -m uvicorn api.server:app --host 127.0.0.1 --port 8000 --no-access-log
```

In another terminal run `npm --prefix react-dashboard run dev` and open http://localhost:5173. Vite proxies /api. The preview works without a backend. Web sign-in needs an OAuth client file at `~/.inbox-intel/credentials.json` configured for `http://localhost:8000/api/auth/callback`. Desktop uses its own loopback port and needs a Desktop OAuth client. Enable Gmail API and allow the intended account in the Google project. Keep secrets outside this repo. Web sessions live in the current browser tab.

## How it works

- **Inbox** imports the first 100 recent inbox and sent results from the last 30 days, including already-read mail. While open it polls for new arrivals every ten minutes on the selected account. Imports overlap by five minutes to tolerate interruptions. Use Settings to import up to 90 days. This is a local archive. Gmail edits, moves, deletions and labels do not continuously mirror. Opening, starring, snoozing, correcting and completing messages changes the local workspace only.
- **Today**, **Tasks**, **Follow-ups** and **Calendar** use message content and thread order. A sent request with no later reply suggests a follow-up after five days. Check inferred dates, particularly time zones and quoted text. Date-only suggestions default to 23:59 local time. Edit reminders and labels from Organise message. Google Calendar opens an event for review in the browser. Only save it if the proposed title and time are right.
- **Local AI** needs a running Ollama service and a local language model. Install or choose one in Settings. The app classifies up to 200 messages per sync. Ask AI can also use `nomic-embed-text` for hybrid search, indexing up to 24 documents per search. When inference is unavailable, keyword search, local rules, and deterministic workflow suggestions still work. AI answers reference source messages. Review original messages before acting.
- **Files** indexes supported text and PDF attachments. Limits include 4 MiB per file, 12 files per message and the first 12 PDF pages. OCR for PNG and JPEG requires Tesseract on PATH. Only text previews and the search index are retained. Duplicate flags use file content.
- **Applications** groups matching company and role names. Correct either field or update stages in Organise message. Compare offers, practice interview questions and check résumé keywords. JSON or CSV postings and pasted résumé versions are local to that view. Changing views clears them.
- **Rules** accepts a limited grammar. Preview examples such as “From @example.org mark urgent” or “Subject contains invoice mark finance”. Newer matching rules win. Individual edits take priority. Warnings are heuristics. Unsubscribe links require confirmation and open an external website.
- **Replies** can use local draft generation or manual editing. Compose, Forward and Follow up save Gmail drafts. Sending a reply requires confirmation and has an eight-second undo window. Undo leaves the Gmail draft in place.
- **Analytics** includes CSV and PDF exports. Review and correction rates describe the messages manually checked. They do not establish general model accuracy.

## Privacy and upgrades

Gmail and Google sign-in use Google's services. Google Calendar and external links open only when selected. Local model installation downloads model weights. Inference is restricted to loopback. Gmail bodies, extracted text, generated suggestions and local edits are stored in SQLite on this machine. The database is not encrypted by the app. Protect the device and its backups. Disconnecting removes saved access for the account but keeps imported data. A web token file is owner-only and can be encrypted by configuring TOKEN_ENCRYPTION_KEY. Desktop defaults to the OS keyring.

Back up an existing profile before first launch. Database initialization migrates legacy rows into a composite mailbox and message key. Old messages without an owner remain unassigned. Reimport mail under the correct Gmail account. No real Gmail credentials are needed for checks.

## Verification

```sh
.venv/bin/python -m pytest -q
npm --prefix react-dashboard test
npm --prefix react-dashboard run build
.venv/bin/python desktop/smoke.py
cargo test --manifest-path src-tauri/Cargo.toml --locked --release
```

The [CI workflow](.github/workflows/checks.yml) runs these checks on macOS. The smoke test uses a temporary home. It also accepts the bundled inbox-backend executable path. For manual acceptance, try a sample message, edit its task, mark it done, check Done, try a rule preview and switch themes. Use a dedicated test Google account and installed model for live verification. Do not test sending against real recipients.
