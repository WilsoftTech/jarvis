//! Opt-in integration check. Only this test WebView receives synthetic input.
use super::*;
use std::time::{Duration, Instant};

fn until(label: &str, condition: impl Fn() -> bool) {
    let start = Instant::now();
    while !condition() {
        assert!(
            start.elapsed() < Duration::from_secs(25),
            "Timed out at {label}"
        );
        thread::sleep(Duration::from_millis(100));
    }
}

fn exercise(app: &AppHandle) {
    until("window creation", || {
        app.get_webview_window("main").is_some() && app.tray_by_id("jarvis").is_some()
    });
    let window = app.get_webview_window("main").unwrap();
    let second = std::fs::OpenOptions::new()
        .write(true)
        .open(
            app.path()
                .app_local_data_dir()
                .unwrap()
                .join("desktop.lock"),
        )
        .unwrap();
    assert!(second.try_lock().is_err());
    let status = || app.state::<Shared>().lock().unwrap().snapshot().0;
    assert!(app.tray_by_id("jarvis").is_some());
    until("visible", || window.is_visible().unwrap());
    tray_action(app, "hide");
    until("dismissed", || !window.is_visible().unwrap());
    tray_action(app, "show");
    until("reopened", || window.is_visible().unwrap());
    println!("Tray registered, dismissed and restored");
    for action in ["Deny", "Approve once", "Approve once"] {
        window.eval(r#"{
            const timer=setInterval(()=>{
                const input=document.querySelector("input");
                if(!input)return;
                clearInterval(timer);
                Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,"value").set.call(input,"Reply with just the word hello.");
                input.dispatchEvent(new Event("input",{bubbles:true}));
                setTimeout(()=>document.querySelector("form").requestSubmit(),100);
            },100);
        }"#).unwrap();
        until("review", || status() == "review");
        window.eval(format!(r#"{{
            const timer=setInterval(()=>{{
                const btn=[...document.querySelectorAll("button")].find(b=>b.textContent==="{action}");
                if(btn && !btn.disabled){{clearInterval(timer);btn.click();}}
            }},100);
        }}"#)).unwrap();
        if action == "Deny" {
            until("denied", || status() == "ready");
            println!("Denied from React");
        } else if app.state::<Shared>().lock().unwrap().snapshot().1 == 2 {
            until("reply", || matches!(status(), "answer" | "failed"));
            assert_eq!(status(), "answer");
            println!("Approved, received local reply");
        } else {
            until("active", || status() == "running");
            tray_action(app, "stop");
            assert_eq!(status(), "stopped");
            let flag = emergency_flag().unwrap();
            assert!(flag.exists() && emergency_active());
            // Clear the shared stop this check raised, as the operator would.
            std::fs::remove_file(&flag).unwrap();
            println!("Stopped during inference and latched the shared stop");
        }
    }
}

#[test]
#[ignore = "opens a test window and sends a synthetic question to local Ollama"]
fn desktop() {
    let app = builder()
        .any_thread()
        .build(tauri::generate_context!())
        .unwrap();
    let handle = app.handle().clone();
    let worker = thread::spawn(move || {
        let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| exercise(&handle)));
        tray_action(&handle, "exit");
        result.is_ok()
    });
    assert_eq!(app.run_return(|_, _| {}), 0);
    assert!(worker.join().unwrap());
}
