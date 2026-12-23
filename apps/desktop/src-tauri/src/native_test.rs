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
    // First-run profiles require an explicit local choice before fixture questions.
    window
        .eval(r#"document.querySelector(".welcome .modelPicker .primary")?.click()"#)
        .unwrap();
    if std::env::var("JARVIS_TEST_DRAFT_ONLY").as_deref() == Ok("1") {
        exercise_drafts(app, &window);
        return;
    }
    exercise_voice(app, &window);
    for (round, action) in ["Deny", "Approve once", "Approve once"]
        .into_iter()
        .enumerate()
    {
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
        } else if round == 1 {
            until("reply", || matches!(status(), "answer" | "failed"));
            assert_eq!(status(), "answer");
            println!("Approved, received local reply");
        } else {
            until("active", || status() == "running");
            // An open microphone closes with the emergency stop too.
            let voice = || app.state::<Hearing>().lock().unwrap().snapshot();
            assert!(hear(app, "fixture what is the date"));
            let opened = Instant::now();
            while !matches!(voice().0, "wake" | "listening") {
                assert!(
                    opened.elapsed() < Duration::from_secs(25),
                    "Microphone never opened"
                );
                thread::sleep(Duration::from_millis(2));
            }
            let start = Instant::now();
            tray_action(app, "stop");
            assert_eq!(status(), "stopped");
            while voice().0 != "off" {
                assert!(
                    start.elapsed() < Duration::from_secs(5),
                    "Microphone stayed open"
                );
                thread::sleep(Duration::from_millis(2));
            }
            assert_eq!(voice().2, "");
            println!(
                "Emergency stop released the voice worker in {} ms",
                start.elapsed().as_millis()
            );
            assert!(!hear(app, "fixture hello"));
            let flag = emergency_flag().unwrap();
            assert!(flag.exists() && emergency_active());
            // Clear the shared stop this check raised, as the operator would.
            std::fs::remove_file(&flag).unwrap();
            println!("Stopped during inference and latched the shared stop");
        }
    }
}

// Test-only WebView. Use generated Windows speech and deny both synthetic reviews.
fn exercise_drafts(app: &AppHandle, window: &WebviewWindow) {
    let session = || app.state::<Shared>().lock().unwrap().snapshot();
    let heard = || app.state::<Hearing>().lock().unwrap().snapshot();
    for choice in ["Keep draft", "Use dictation"] {
        window.eval(r#"{
            const timer = setInterval(() => {
                const input = document.querySelector("form input");
                if (!input) return;
                clearInterval(timer);
                Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,"value").set.call(input,"Typed draft");
                input.dispatchEvent(new Event("input",{bubbles:true}));
            }, 50);
        }"#).unwrap();
        assert!(hear(app, "fixture how many days are in a week"));
        until("dictation", || heard().0 == "off");
        assert_eq!(heard().2, "question");
        window.eval(format!(r#"{{
            const timer = setInterval(() => {{
                const button = [...document.querySelectorAll("button")].find(b=>b.textContent==="{choice}");
                if (!button) return;
                clearInterval(timer);
                const input = document.querySelector("form input");
                if (input.value !== "Typed draft" || document.querySelector("form button:enabled")
                    || !document.querySelector("footer .mic:disabled")) return;
                button.click();
                setTimeout(() => document.querySelector("form").requestSubmit(), 200);
            }}, 50);
        }}"#)).unwrap();
        until("selected draft review", || session().0 == "review");
        let expected = if choice == "Keep draft" {
            "Typed draft".to_string()
        } else {
            heard().3
        };
        assert_eq!(session().2, expected);
        click(window, "Deny");
        until("denied", || session().0 == "ready");
        println!("{choice} reached review with the selected text and was denied");
    }
}

fn click(window: &WebviewWindow, label: &str) {
    window
        .eval(format!(
            r#"{{
            const timer=setInterval(()=>{{
                const btn=[...document.querySelectorAll("button")].find(b=>b.textContent.startsWith("{label}"));
                if(btn && !btn.disabled){{clearInterval(timer);btn.click();}}
            }},100);
        }}"#
        ))
        .unwrap();
}

// Windows speech with generated audio and memory output. The microphone and speakers stay closed.
fn exercise_voice(app: &AppHandle, window: &WebviewWindow) {
    let heard = || app.state::<Hearing>().lock().unwrap().snapshot();
    let session = || app.state::<Shared>().lock().unwrap().snapshot();
    assert!(hear(app, "fixture what time is it"));
    assert!(!hear(app, "fixture hello"), "one turn at a time");
    until("spoken command", || heard().0 == "off");
    assert_eq!(heard().2, "reply");
    assert!(heard().3.starts_with("The time is"));
    println!("Spoken command answered locally: {}", heard().3);

    assert!(hear(app, "fixture how many days are in a week"));
    until("transcript", || heard().0 == "off");
    assert_eq!(heard().2, "question");
    // The view places the transcript in the question box. Only Review proposes it.
    thread::sleep(Duration::from_millis(600));
    assert_eq!(session().0, "ready");
    click(window, "Review");
    until("review", || session().0 == "review");
    assert_eq!(session().2, heard().3);
    click(window, "Deny");
    until("denied", || session().0 == "ready");
    println!("Dictated question placed for review, then denied");

    for (request, stages) in [
        (
            "fixture what is the date".to_string(),
            ["wake", "listening"],
        ),
        (
            format!("render {}", "Interrupted reply. ".repeat(15)),
            ["speaking", "speaking"],
        ),
    ] {
        assert!(hear(app, &request));
        // Generated audio passes the listening stages quickly, so poll tightly.
        let begun = Instant::now();
        while !stages.contains(&heard().0) {
            assert!(
                begun.elapsed() < Duration::from_secs(25),
                "Timed out at {stages:?}"
            );
            thread::sleep(Duration::from_millis(2));
        }
        let stage = heard().0;
        let start = Instant::now();
        app.state::<Hearing>().lock().unwrap().mute();
        while heard().0 != "off" {
            assert!(
                start.elapsed() < Duration::from_secs(5),
                "Worker kept the device"
            );
            thread::sleep(Duration::from_millis(2));
        }
        assert_eq!(heard().2, "", "a muted turn reports nothing");
        println!(
            "Muted while {stage}; worker exited in {} ms",
            start.elapsed().as_millis()
        );
    }
    // The panel's own Mute button, then Esc dismissal, each end a turn. Left alone, this turn
    // takes over two seconds and ends with a spoken reply, so an empty result proves the mute.
    for how in ["button", "escape"] {
        assert!(hear(app, "fixture what is the date"));
        if how == "button" {
            click(window, "■ Mute");
        } else {
            window
                .eval(r#"window.dispatchEvent(new KeyboardEvent("keydown",{key:"Escape"}))"#)
                .unwrap();
        }
        until("released", || heard().0 == "off");
        assert_eq!(heard().2, "");
        println!("Panel {how} ended a voice turn");
    }
    until("hidden", || !window.is_visible().unwrap());
    tray_action(app, "show");
    until("reopened", || window.is_visible().unwrap());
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
