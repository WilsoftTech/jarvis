use crate::session::Session;
use std::{
    io::Write,
    os::windows::process::CommandExt,
    path::PathBuf,
    process::{ChildStdin, Command, Stdio},
    sync::Mutex,
    thread,
    time::Duration,
};
use tauri::{
    menu::MenuBuilder,
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    AppHandle, Manager, State, WebviewWindow, WindowEvent,
};

type Shared = Mutex<Session>;

fn checkout() -> Option<PathBuf> {
    let exe = std::env::current_exe().ok()?;
    Some(
        exe.ancestors()
            .find(|p| p.ends_with("apps/desktop/src-tauri"))?
            .ancestors()
            .nth(3)?
            .to_path_buf(),
    )
}

// The shared emergency stop of every JARVIS process in this checkout. See apps/backend/emergency.py.
fn emergency_flag() -> Option<PathBuf> {
    Some(checkout()?.join("data").join("emergency.stop"))
}

// Fails closed: an unknown checkout or an entry that cannot be inspected counts as stopped.
fn emergency_active() -> bool {
    match emergency_flag() {
        Some(flag) => !matches!(
            std::fs::symlink_metadata(flag),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound
        ),
        None => true,
    }
}

fn trigger_emergency() {
    if let Some(flag) = emergency_flag() {
        if let Some(parent) = flag.parent() {
            let _ = std::fs::create_dir_all(parent);
        }
        let _ = std::fs::OpenOptions::new()
            .create(true)
            .truncate(false)
            .write(true)
            .open(flag);
    }
}

fn launch(app: AppHandle, id: u32, text: &str) -> Option<ChildStdin> {
    let root = checkout()?;
    let python = root.join(".venv/Scripts/python.exe");
    if !root.join("apps/backend/desktop.py").is_file() {
        return None;
    }
    let mut child = Command::new(python)
        .args(["-E", "-s", "-B", "-m", "apps.backend.desktop"])
        .current_dir(root)
        .env_remove("JARVIS_API_TOKEN")
        .creation_flags(0x08000000)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .ok()?;
    let mut input = child.stdin.take()?;
    if writeln!(input, "{text}").is_err() {
        drop(input);
        let _ = child.wait();
        return None;
    }
    thread::spawn(move || {
        let reply = child
            .wait_with_output()
            .ok()
            .filter(|o| o.status.success() && o.stdout.len() <= 65536)
            .and_then(|o| String::from_utf8(o.stdout).ok());
        app.state::<Shared>().lock().unwrap().finish(id, reply);
    });
    Some(input)
}

#[tauri::command]
fn snapshot(state: State<Shared>) -> (&'static str, u32, String) {
    state.lock().unwrap().snapshot()
}

#[tauri::command]
fn propose(question: String, state: State<Shared>, window: WebviewWindow) -> bool {
    window.is_visible().unwrap_or(false) && state.lock().unwrap().propose(question)
}

#[tauri::command]
fn decide(id: u32, approve: bool, app: AppHandle, state: State<Shared>) {
    state
        .lock()
        .unwrap()
        .decide(id, approve, |question| launch(app, id, question));
}

#[tauri::command]
fn dismiss(window: WebviewWindow, state: State<Shared>) {
    state.lock().unwrap().clear();
    let _ = window.hide();
}

#[tauri::command]
fn drag(window: WebviewWindow) {
    let _ = window.start_dragging();
}

#[tauri::command]
fn clear(state: State<Shared>) {
    state.lock().unwrap().clear();
}

// Stops this assistant only. Exit uses it so leaving never latches other processes.
fn halt(state: State<Shared>) {
    state.lock().unwrap().stop();
}

#[tauri::command]
fn stop(state: State<Shared>) {
    trigger_emergency();
    halt(state);
}

fn tray_action(app: &AppHandle, action: &str) {
    let state = app.state::<Shared>();
    if action == "exit" {
        halt(state);
        app.exit(0);
        return;
    }
    if let Some(window) = app.get_webview_window("main") {
        match action {
            "hide" => dismiss(window, state),
            "show" | "stop" => {
                if action == "stop" {
                    stop(state);
                }
                let _ = window.unminimize();
                let _ = window.show();
                let _ = window.set_focus();
            }
            _ => {}
        }
    }
}

fn builder() -> tauri::Builder<tauri::Wry> {
    tauri::Builder::default()
        .manage(Shared::default())
        .invoke_handler(tauri::generate_handler![
            snapshot, propose, decide, dismiss, drag, clear, stop
        ])
        .setup(|app| {
            // One assistant per user. The OS releases this empty file lock even after a crash.
            let dir = app.path().app_local_data_dir()?;
            std::fs::create_dir_all(&dir)?;
            let instance = std::fs::OpenOptions::new()
                .create(true)
                .truncate(false)
                .write(true)
                .open(dir.join("desktop.lock"))?;
            if instance.try_lock().is_err() {
                app.handle().exit(0);
                return Ok(());
            }
            app.manage(instance);
            if emergency_active() {
                halt(app.state::<Shared>());
            }
            let watcher = app.handle().clone();
            thread::spawn(move || loop {
                thread::sleep(Duration::from_millis(50));
                if emergency_active() {
                    halt(watcher.state::<Shared>());
                    return;
                }
            });
            let menu = MenuBuilder::new(app)
                .text("show", "Open JARVIS")
                .text("hide", "Dismiss")
                .separator()
                .text("stop", "Emergency stop")
                .text("exit", "Exit JARVIS")
                .build()?;
            TrayIconBuilder::with_id("jarvis")
                .icon(
                    app.default_window_icon()
                        .ok_or("Missing tray icon")?
                        .clone(),
                )
                .tooltip("JARVIS · Wilsoft Labs")
                .menu(&menu)
                .show_menu_on_left_click(false)
                .on_menu_event(|app, event| tray_action(app, event.id().as_ref()))
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        tray_action(tray.app_handle(), "show");
                    }
                })
                .build(app)?;
            Ok(())
        })
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                tray_action(window.app_handle(), "hide");
            }
        })
}

pub fn run() {
    builder()
        .run(tauri::generate_context!())
        .expect("Desktop initialization failed");
}

#[cfg(test)]
#[path = "native_test.rs"]
mod native_test;
