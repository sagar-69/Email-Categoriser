#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde_json::Value;
use std::{
    io::{self, BufRead, BufReader},
    process::{Command, Stdio},
    sync::{Arc, Mutex},
    thread,
    time::{Duration, Instant},
};
use tauri::{
    menu::{CheckMenuItem, Menu, MenuItem},
    tray::TrayIconBuilder,
    webview::NewWindowResponse,
    AppHandle, Manager, Url, WebviewUrl, WebviewWindow, WebviewWindowBuilder, WindowEvent,
};
use tauri_plugin_autostart::ManagerExt;
use tauri_plugin_global_shortcut::{GlobalShortcutExt, ShortcutState};
use tauri_plugin_notification::NotificationExt;

type Origin = Arc<Mutex<Option<String>>>;

// Webview navigation stays inside the current sidecar. Don't grant any Tauri
// commands to remote content. HTTPS links open outside this trust boundary.
fn open_external(url: &Url) {
    if url.scheme() != "https" {
        return;
    }
    #[cfg(target_os = "macos")]
    let mut cmd = Command::new("/usr/bin/open");
    #[cfg(target_os = "linux")]
    let mut cmd = Command::new("xdg-open");
    #[cfg(target_os = "windows")]
    let mut cmd = {
        let mut shell = Command::new("rundll32.exe");
        shell.arg("url.dll,FileProtocolHandler");
        shell
    };
    let _ = cmd
        .arg(url.as_str())
        .spawn()
        .map(|mut child| thread::spawn(move || child.wait()));
}

fn backend_command() -> io::Result<Command> {
    #[cfg(debug_assertions)]
    {
        let repo = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .parent()
            .unwrap();
        let python = if cfg!(windows) {
            ".venv/Scripts/python.exe"
        } else {
            ".venv/bin/python"
        };
        let mut command = Command::new(repo.join(python));
        command.current_dir(repo).args(["-m", "desktop.backend"]);
        Ok(command)
    }
    #[cfg(not(debug_assertions))]
    {
        let mut path = std::env::current_exe()?;
        path.set_file_name(format!("inbox-backend{}", std::env::consts::EXE_SUFFIX));
        Ok(Command::new(path))
    }
}

fn parse_ready(raw: &str) -> Option<Url> {
    let url = Url::parse(raw).ok()?;
    (url.scheme() == "http"
        && url.host_str() == Some("127.0.0.1")
        && url.port().is_some()
        && url.path().starts_with("/desktop/start/"))
    .then_some(url)
}

fn supervise(window: &WebviewWindow, origin: &Origin) -> Result<(), Box<dyn std::error::Error>> {
    let mut command = backend_command()?;
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x08000000); // CREATE_NO_WINDOW
    }
    // Keep stdin open for the lifetime of the app. Closing it, including on a
    // crash, signals the backend to stop serving and release SQLite cleanly.
    let mut child = command
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()?;
    let started = Instant::now();
    let (tx, rx) = std::sync::mpsc::channel();
    let out = child.stdout.take().unwrap();
    thread::spawn(move || {
        for line in BufReader::new(out).lines().map_while(Result::ok) {
            if let Ok(event) = serde_json::from_str::<Value>(&line) {
                if tx.send(event).is_err() {
                    break;
                }
            }
        }
    });

    loop {
        match rx.recv_timeout(Duration::from_secs(1)) {
            Ok(event) if event["type"] == "ready" => {
                let url = parse_ready(event["url"].as_str().unwrap_or_default())
                    .ok_or("Invalid local backend address")?;
                *origin.lock().unwrap() = Some(url.origin().ascii_serialization());
                window.navigate(url)?;
            }
            Ok(event) if event["type"] == "notify" => {
                if let (Some(title), Some(body)) = (event["title"].as_str(), event["body"].as_str())
                {
                    let _ = window
                        .app_handle()
                        .notification()
                        .builder()
                        .title(title)
                        .body(body)
                        .show();
                }
            }
            Err(std::sync::mpsc::RecvTimeoutError::Disconnected) => break,
            _ => {}
        }
        if origin.lock().unwrap().is_none() && started.elapsed() > Duration::from_secs(120) {
            child.kill()?;
            break;
        }
    }
    child.stdin.take();
    let status = child.wait()?;
    Err(format!("Local server exited ({status})").into())
}

fn reveal(app: &AppHandle, quick: bool) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
        if quick {
            let _ = window.eval("window.dispatchEvent(new CustomEvent('inbox:quick'))");
        }
    }
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_autostart::Builder::new().build())
        .plugin(tauri_plugin_notification::init())
        .plugin(tauri_plugin_global_shortcut::Builder::new().build())
        .setup(|app| {
            let origin: Origin = Default::default();
            let allowed = origin.clone();
            let window = WebviewWindowBuilder::new(app, "main", WebviewUrl::default())
                .title("Inbox Intel")
                .inner_size(1280.0, 820.0)
                .min_inner_size(740.0, 520.0)
                .center()
                .initialization_script("window.__INBOX_DESKTOP__ = true; if (location.pathname.startsWith('/desktop/start/')) history.replaceState(null, '', '/');")
                .on_navigation(move |url| {
                    if url.host_str()==Some("tauri.localhost") ||
                        url.scheme()=="tauri" ||
                        allowed.lock().unwrap().as_ref() == Some(&url.origin().ascii_serialization()) {
                        return true;
                    }
                    open_external(url);
                    false
                })
                .on_new_window(|url, _| {
                    open_external(&url);
                    NewWindowResponse::Deny
                })
                .build()?;

            let show = MenuItem::with_id(app,"show","Show Inbox Intel",true,None::<&str>)?;
            let launch = CheckMenuItem::with_id(app, "launch", "Launch at login", true,
                app.autolaunch().is_enabled().unwrap_or(false), None::<&str>)?;
            let quit = MenuItem::with_id(app,"quit","Quit Inbox Intel",true,None::<&str>)?;
            let menu = Menu::with_items(app, &[&show, &launch, &quit])?;
            TrayIconBuilder::new()
                .icon(app.default_window_icon().unwrap().clone())
                .tooltip("Inbox Intel")
                .menu(&menu)
                .on_menu_event(move |app, event| match event.id.as_ref() {
                    "show" => reveal(app,false),
                    "launch" => {
                        let auto = app.autolaunch();
                        let enabled = launch.is_checked().unwrap_or(false);
                        let result = if enabled { auto.enable() } else { auto.disable() };
                        if result.is_err() {
                            let _ = launch.set_checked(!enabled);
                        }
                    },
                    "quit" => app.exit(0),
                    _ => {}
                }).build(app)?;
            if let Err(err) = app.global_shortcut().on_shortcut("CmdOrControl+Shift+I", |app,_,event| {
                if event.state == ShortcutState::Pressed {
                    reveal(app, true);
                }
            }) {
                eprintln!("Shortcut unavailable: {err}");
            }
            thread::spawn(move || {
                for attempt in 0..2 {
                    if let Err(e) = supervise(&window, &origin) {
                        eprintln!("Inbox Intel backend: {e}");
                    }
                    *origin.lock().unwrap() = None;
                    let message = if attempt == 0 {
                        "Reconnecting to Inbox Intel…"
                    } else {
                        "Could not start the local server. Check the configuration in ~/.inbox-intel, then quit from the tray and reopen Inbox Intel."
                    };
                    let _ = window.eval(format!("document.body.textContent = '{message}'"));
                    thread::sleep(Duration::from_secs(1));
                }
            });
            Ok(())
        })
        .on_window_event(|window,event| {
            if let WindowEvent::CloseRequested {api, ..} = event {
                api.prevent_close();
                let _ = window.hide();
            }
        })
        .build(tauri::generate_context!())
        .expect("Unable to start Inbox Intel")
        .run(|_app, _event| {
            #[cfg(target_os="macos")]
            if let tauri::RunEvent::Reopen {..} = _event {
                reveal(_app, false);
            }
        });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_redirect_to_loopback_bootstrap() {
        assert!(parse_ready("http://127.0.0.1:52734/desktop/start/secret").is_some());
        for url in [
            "http://127.0.0.1:1200/api/auth/accounts",
            "http://127.0.0.1@evil.example:1200/desktop/start/token",
            "http://localhost:1200/desktop/start/token",
            "file:///desktop/start/token",
        ] {
            assert!(parse_ready(url).is_none());
        }
    }
}
