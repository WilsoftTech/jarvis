use crate::session::Session;
use crate::task::{request_ok, Snapshot, Task};
use crate::voice::Voice;
use std::{
    ffi::OsString,
    io::{BufRead, BufReader, Read, Write},
    os::windows::process::CommandExt,
    path::{Path, PathBuf},
    process::{Child, ChildStdin, Command, Stdio},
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
type Hearing = Mutex<Voice>;
type Tasks = Mutex<Task>;

// Where code, Python and data live. Mirrors core.config.resolve_home in the backend.
// An installed release has app/release.json beside the executable and keeps data in the
// per-user folder, which upgrades and rollbacks never replace. A development build runs from
// target/ inside the checkout and uses the checkout's virtual environment and data/.
pub(crate) struct Layout {
    pub code: PathBuf,
    pub python: PathBuf,
    pub home: PathBuf,
    pub installed: bool,
}

const BUNDLE_ID: &str = "com.wilsoftlabs.jarvis";

pub(crate) fn layout_for(exe: &Path, local_app_data: Option<OsString>) -> Option<Layout> {
    let dir = exe.parent()?;
    if dir.join("app").join("release.json").is_file() {
        let base = PathBuf::from(local_app_data?);
        if !base.is_absolute() {
            return None;
        }
        return Some(Layout {
            code: dir.join("app"),
            python: dir.join("runtime").join("python.exe"),
            home: base.join(BUNDLE_ID),
            installed: true,
        });
    }
    let root = exe
        .ancestors()
        .find(|p| p.ends_with("apps/desktop/src-tauri"))?
        .ancestors()
        .nth(3)?
        .to_path_buf();
    Some(Layout {
        code: root.clone(),
        python: root.join(".venv/Scripts/python.exe"),
        home: root,
        installed: false,
    })
}

fn layout() -> Option<Layout> {
    layout_for(
        &std::env::current_exe().ok()?,
        std::env::var_os("LOCALAPPDATA"),
    )
}

// The shared emergency stop of every JARVIS process using this data. See apps/backend/emergency.py.
fn emergency_flag() -> Option<PathBuf> {
    Some(layout()?.home.join("data").join("emergency.stop"))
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

// An installed release records its data format and backs up data from another release before
// first use. The assistant stays unavailable if that fails, for example after a rollback onto
// data written by a newer release. A development checkout prepares nothing.
fn prepare_data() -> bool {
    let Some(place) = layout() else {
        return false;
    };
    if !place.installed {
        return true;
    }
    Command::new(place.python)
        .args(["-E", "-s", "-B", "-m", "apps.backend.release", "prepare"])
        .current_dir(place.code)
        .env_remove("JARVIS_API_TOKEN")
        .creation_flags(0x08000000)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .is_ok_and(|status| status.success())
}

// A fixed backend module of this code tree with private pipes and no console window.
fn worker(module: &str, file: &str) -> Option<Child> {
    let place = layout()?;
    if !place.code.join(file).is_file() {
        return None;
    }
    Command::new(place.python)
        .args(["-E", "-s", "-B", "-m", module])
        .current_dir(place.code)
        .env_remove("JARVIS_API_TOKEN")
        .creation_flags(0x08000000)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .ok()
}

fn launch(app: AppHandle, id: u32, text: &str, route: &str) -> Option<ChildStdin> {
    let mut child = if route.is_empty() {
        worker("apps.backend.desktop", "apps/backend/desktop.py")?
    } else {
        worker("apps.backend.cloud", "apps/backend/cloud.py")?
    };
    let mut input = child.stdin.take()?;
    if (!route.is_empty() && writeln!(input, "{route}").is_err())
        || writeln!(input, "{text}").is_err()
    {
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
        let answer = {
            let state = app.state::<Shared>();
            let mut session = state.lock().unwrap();
            session.finish(id, reply);
            session.snapshot()
        };
        if answer.0 == "answer" && answer.1 == id {
            speak(&app, &answer.2);
        }
    });
    Some(input)
}

// One voice worker turn. The request is fixed by the host: the view never chooses it.
fn hear(app: &AppHandle, request: &str) -> bool {
    hear_with(app, request, "")
}

// A capture turn whose questions go to the model the operator chose for voice.
fn hear_with(app: &AppHandle, request: &str, route: &str) -> bool {
    if !route.is_empty() && !crate::session::route_ok(route) {
        return false;
    }
    let handsfree = request == "handsfree";
    let request = if route.is_empty() {
        request.to_owned()
    } else {
        format!("{request} {route}")
    };
    let handle = app.clone();
    let hearing = app.state::<Hearing>();
    let mut voice = hearing.lock().unwrap();
    let started = voice
        .start(handsfree, move |id| {
            let mut child = worker("apps.backend.voice.pipe", "apps/backend/voice/pipe.py")?;
            let job = crate::voice_job::attach(&mut child)?;
            let mut input = child.stdin.take()?;
            let output = child.stdout.take()?;
            if writeln!(input, "{request}").is_err() {
                drop(job);
                let _ = child.wait();
                return None;
            }
            thread::spawn(move || {
                let hearing = handle.state::<Hearing>();
                // Never block the watchdog on a worker stuck in a native call or a pipe read.
                let success = thread::scope(|scope| {
                    let reader = scope.spawn(|| {
                        crate::voice_job::read_events(output, handsfree, |line| {
                            let spoken = {
                                let mut voice = hearing.lock().unwrap();
                                voice.update(id, line);
                                voice.take_task()
                            };
                            if let Some(request) = spoken {
                                spoken_task(&handle, &request);
                            }
                        })
                    });
                    let ok = crate::voice_job::supervise(child, job, || {
                        hearing.lock().unwrap().watchdog()
                    });
                    reader.join().unwrap_or(false) && ok
                });
                hearing.lock().unwrap().ended(id, success);
                if handsfree {
                    update_tray(&handle);
                }
            });
            Some(input)
        })
        .is_some();
    if started {
        voice.answered_by(route);
    }
    started
}

// A spoken app task from the current voice worker. The panel comes forward because every
// step still needs a click on the visible panel. Speech never reaches the step decision.
fn spoken_task(app: &AppHandle, request: &str) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
    if request_ok(request) && ask_allowed(app) {
        plan_task(app, request);
    }
}

// One application-control task. The request goes to the worker once; decisions follow.
fn plan_task(app: &AppHandle, request: &str) -> bool {
    let request = request.to_owned();
    let handle = app.clone();
    app.state::<Tasks>()
        .lock()
        .unwrap()
        .begin(move |id| {
            let mut child = worker("apps.backend.hands.pipe", "apps/backend/hands/pipe.py")?;
            let mut input = child.stdin.take()?;
            let output = child.stdout.take()?;
            if writeln!(input, "plan {request}").is_err() {
                drop(input);
                let _ = child.kill();
                let _ = child.wait();
                return None;
            }
            thread::spawn(move || {
                // At most 64 KiB per task. Each line is checked against the protocol.
                for line in BufReader::new(output.take(65536)).lines() {
                    let Ok(line) = line else { break };
                    handle.state::<Tasks>().lock().unwrap().update(id, &line);
                }
                let _ = child.wait();
                handle.state::<Tasks>().lock().unwrap().ended(id);
            });
            Some(input)
        })
        .is_some()
}

// Reads a local answer aloud when the operator turned that on and the device is free.
fn speak(app: &AppHandle, text: &str) {
    let words = text.split_whitespace().collect::<Vec<_>>().join(" ");
    let words: String = words
        .chars()
        .filter(|c| !c.is_control())
        .take(400)
        .collect();
    let wanted = app.state::<Hearing>().lock().unwrap().speak_replies;
    if wanted && !words.is_empty() && !emergency_active() {
        hear(app, &format!("speak {words}"));
    }
}

fn ask_allowed(app: &AppHandle) -> bool {
    let phase = app.state::<Shared>().lock().unwrap().snapshot().0;
    matches!(phase, "ready" | "answer" | "failed") && !emergency_active()
}

#[tauri::command]
fn snapshot(state: State<Shared>) -> (&'static str, u32, String, String) {
    let mut session = state.lock().unwrap();
    let (phase, serial, text) = session.snapshot();
    (phase, serial, text, session.route.clone())
}

#[tauri::command]
async fn credential(
    provider: String,
    action: String,
    key: String,
    model: String,
    window: WebviewWindow,
) -> Option<String> {
    if !window.is_visible().unwrap_or(false)
        || window.is_minimized().unwrap_or(true)
        || emergency_active()
        || provider.len() > 16
        || !provider.bytes().all(|c| c.is_ascii_lowercase())
        || !matches!(
            action.as_str(),
            "status" | "check" | "save" | "use" | "remove"
        )
        || model.len() > 128
        || model.chars().any(char::is_control)
        || key.len() > 2048
        || key.chars().any(char::is_control)
    {
        return None;
    }
    tauri::async_runtime::spawn_blocking(move || {
        let mut child = worker("apps.backend.model_keys", "apps/backend/model_keys.py")?;
        write!(child.stdin.take()?, "{provider}\n{action}\n{model}\n{key}").ok()?;
        let output = child.wait_with_output().ok()?;
        let result = std::str::from_utf8(&output.stdout).ok()?.trim();
        if !output.status.success() || result.len() > 132000 {
            return None;
        }
        match result {
            "saved" | "missing" | "invalid" | "offline" | "limited" | "quota" | "denied"
            | "unavailable" | "error" => Some(result.to_owned()),
            _ if action == "check" && result.lines().next() == Some("valid") => {
                Some(result.to_owned())
            }
            _ => None,
        }
    })
    .await
    .ok()
    .flatten()
}

#[tauri::command]
fn propose(
    question: String,
    route: Option<String>,
    state: State<Shared>,
    window: WebviewWindow,
) -> bool {
    window.is_visible().unwrap_or(false)
        && state
            .lock()
            .unwrap()
            .propose_to(question, route.unwrap_or_default())
}

#[tauri::command]
fn decide(
    id: u32,
    approve: bool,
    route: Option<String>,
    app: AppHandle,
    state: State<Shared>,
    window: WebviewWindow,
) {
    let mut session = state.lock().unwrap();
    let target = session.route.clone();
    let allowed = approve
        && route.unwrap_or_default() == target
        && !emergency_active()
        && window.is_visible().unwrap_or(false)
        && !window.is_minimized().unwrap_or(true);
    session.decide(id, allowed, |question| launch(app, id, question, &target));
}

#[tauri::command]
fn dismiss(window: WebviewWindow, state: State<Shared>) {
    state.lock().unwrap().clear();
    window.state::<Hearing>().lock().unwrap().dismiss();
    window.state::<Tasks>().lock().unwrap().cancel();
    let _ = window.hide();
}

#[tauri::command]
fn task(tasks: State<Tasks>) -> Snapshot {
    tasks.lock().unwrap().snapshot()
}

#[tauri::command]
fn act(request: String, app: AppHandle, window: WebviewWindow) -> bool {
    window.is_visible().unwrap_or(false)
        && request_ok(&request)
        && ask_allowed(&app)
        // While hands-free is on, the typed editor is hidden and tasks start by voice.
        && !app.state::<Hearing>().lock().unwrap().handsfree()
        && plan_task(&app, &request)
}

#[tauri::command]
fn step(index: u32, approve: bool, tasks: State<Tasks>, window: WebviewWindow) -> bool {
    // A hidden panel cannot approve. Declining is always allowed.
    (window.is_visible().unwrap_or(false) || !approve)
        && !emergency_active()
        && tasks.lock().unwrap().decide(index, approve)
}

#[tauri::command]
fn end_task(tasks: State<Tasks>) {
    let mut task = tasks.lock().unwrap();
    task.cancel();
    task.clear();
}

#[tauri::command]
fn voice(hearing: State<Hearing>) -> crate::voice::VoiceSnapshot {
    hearing.lock().unwrap().snapshot()
}

#[tauri::command]
fn listen(
    app: AppHandle,
    window: WebviewWindow,
    wake: Option<bool>,
    route: Option<String>,
) -> bool {
    window.is_visible().unwrap_or(false)
        && ask_allowed(&app)
        && hear_with(
            &app,
            if wake.unwrap_or_default() {
                "wake"
            } else {
                "direct"
            },
            &route.unwrap_or_default(),
        )
}

fn update_tray(app: &AppHandle) {
    let active = app.state::<Hearing>().lock().unwrap().handsfree();
    if let Some(tray) = app.tray_by_id("jarvis") {
        let _ = tray.set_tooltip(Some(if active {
            "JARVIS · Hands-free on · Right-click to mute"
        } else {
            "JARVIS · Wilsoft Labs"
        }));
    }
}

#[tauri::command]
fn handsfree(app: AppHandle, window: WebviewWindow, route: Option<String>) -> bool {
    if !window.is_visible().unwrap_or(false)
        || window.is_minimized().unwrap_or(true)
        || !ask_allowed(&app)
        || app.state::<Tasks>().lock().unwrap().snapshot().0 != "off"
    {
        return false;
    }
    let started = hear_with(&app, "handsfree", &route.unwrap_or_default());
    update_tray(&app);
    started
}

#[tauri::command]
fn mute(hearing: State<Hearing>) {
    hearing.lock().unwrap().mute();
}

#[tauri::command]
fn speak_replies(on: bool, hearing: State<Hearing>) {
    let mut voice = hearing.lock().unwrap();
    voice.speak_replies = on;
    if !on {
        voice.mute();
    }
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

fn halt_all(app: &AppHandle) {
    halt(app.state::<Shared>());
    app.state::<Hearing>().lock().unwrap().stop();
    app.state::<Tasks>().lock().unwrap().stop();
}

#[tauri::command]
fn stop(app: AppHandle) {
    trigger_emergency();
    halt_all(&app);
}

fn tray_action(app: &AppHandle, action: &str) {
    if action == "mute" {
        mute(app.state::<Hearing>());
        update_tray(app);
        return;
    }
    if action == "exit" {
        halt_all(app);
        app.exit(0);
        return;
    }
    let state = app.state::<Shared>();
    if let Some(window) = app.get_webview_window("main") {
        match action {
            "hide" => dismiss(window, state),
            "show" | "stop" => {
                if action == "stop" {
                    stop(app.clone());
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
        .manage(Hearing::default())
        .manage(Tasks::default())
        .invoke_handler(tauri::generate_handler![
            snapshot,
            credential,
            propose,
            decide,
            dismiss,
            drag,
            clear,
            stop,
            voice,
            listen,
            handsfree,
            mute,
            speak_replies,
            task,
            act,
            step,
            end_task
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
            if !prepare_data() {
                app.state::<Shared>().lock().unwrap().unavailable();
            } else if emergency_active() {
                halt_all(app.handle());
            }
            let watcher = app.handle().clone();
            thread::spawn(move || loop {
                thread::sleep(Duration::from_millis(50));
                if emergency_active() {
                    halt_all(&watcher);
                    return;
                }
            });
            let menu = MenuBuilder::new(app)
                .text("show", "Open JARVIS")
                .text("hide", "Dismiss")
                .text("mute", "Mute microphone and stop hands-free")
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

#[cfg(test)]
mod layout_tests {
    use super::layout_for;
    use std::path::PathBuf;

    fn scratch(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("jarvis-layout-{}-{name}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn installed_release_uses_per_user_data() {
        let install = scratch("installed");
        std::fs::create_dir_all(install.join("app")).unwrap();
        std::fs::write(install.join("app/release.json"), "{}").unwrap();
        let exe = install.join("jarvis-desktop.exe");
        let local = scratch("local");
        let place = layout_for(&exe, Some(local.clone().into())).unwrap();
        assert!(place.installed);
        assert_eq!(place.code, install.join("app"));
        assert_eq!(place.python, install.join("runtime").join("python.exe"));
        assert_eq!(place.home, local.join("com.wilsoftlabs.jarvis"));
        // Fails closed without an absolute per-user folder.
        assert!(layout_for(&exe, None).is_none());
        assert!(layout_for(&exe, Some("relative".into())).is_none());
        let _ = std::fs::remove_dir_all(install);
        let _ = std::fs::remove_dir_all(local);
    }

    #[test]
    fn development_build_uses_the_checkout() {
        let root = scratch("checkout");
        let exe = root.join("apps/desktop/src-tauri/target/release/jarvis-desktop.exe");
        let place = layout_for(&exe, None).unwrap();
        assert!(!place.installed);
        assert_eq!(place.home, root);
        assert_eq!(place.python, root.join(".venv/Scripts/python.exe"));
        let elsewhere = root.join("loose/jarvis-desktop.exe");
        assert!(layout_for(&elsewhere, None).is_none());
        let _ = std::fs::remove_dir_all(root);
    }
}
