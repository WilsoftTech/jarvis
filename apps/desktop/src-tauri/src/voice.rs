//! The assistant's microphone and speaker. One worker at a time. Only hands-free mode survives dismissal.
//!
//! The host owns this state, so the indicator reflects the worker and not the view. Closing
//! the worker's stdin cancels its turn and releases the device. A muted or stopped turn is
//! shown as closing until the worker exits, and its later output is ignored.
use std::process::ChildStdin;
use std::time::{Duration, Instant};

pub type VoiceSnapshot = (
    &'static str,
    u32,
    &'static str,
    String,
    bool,
    Option<u8>,
    String,
    bool,
    String,
);

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Stage {
    Off,
    Opening,
    Wake,
    Listening,
    Transcribing,
    Looking,
    Speaking,
    Closing,
}

impl Stage {
    fn name(self) -> &'static str {
        match self {
            Stage::Off => "off",
            Stage::Opening => "opening",
            Stage::Wake => "wake",
            Stage::Listening => "listening",
            Stage::Transcribing => "transcribing",
            Stage::Looking => "looking",
            Stage::Speaking => "speaking",
            Stage::Closing => "closing",
        }
    }
}

#[derive(Default)]
pub struct Voice {
    serial: u32,
    stage: Option<Stage>,
    pipe: Option<ChildStdin>,
    kind: &'static str,
    text: String,
    level: Option<u8>,
    preview: String,
    expires: Option<Instant>,
    standby: Option<Instant>,
    task: Option<String>,
    stopped: bool,
    route: String,
    pub speak_replies: bool,
}

/// What a worker line means, or None for anything outside the protocol.
pub fn parse(line: &str) -> Option<(&'static str, &str)> {
    let (event, value) = line.split_once(' ')?;
    if value.is_empty() || value.len() > 1024 || value.chars().any(char::is_control) {
        return None;
    }
    let event = match event {
        "stage" => {
            return ["opening", "wake", "listening", "transcribing", "looking", "speaking"]
                .into_iter()
                .find(|s| *s == value)
                .map(|s| ("stage", s))
        }
        "level"
            if value.bytes().all(|b| b.is_ascii_digit())
                && value.parse::<u8>().is_ok_and(|n| n <= 100) =>
        {
            "level"
        }
        "heard" if value.chars().count() <= 96 => "heard",
        "task" if value.chars().count() <= 512 => "task",
        "question" => "question",
        "reply" => "reply",
        "notice" => "notice",
        _ => return None,
    };
    Some((event, value))
}

impl Voice {
    pub(crate) fn stage(&self) -> Stage {
        self.stage.unwrap_or(Stage::Off)
    }

    /// Keep all recognition text private until a successful exit.
    pub fn snapshot(&mut self) -> VoiceSnapshot {
        if self
            .expires
            .is_some_and(|deadline| Instant::now() >= deadline)
        {
            self.preview.clear();
            self.expires = None;
        }
        let done = self.stage() == Stage::Off;
        (
            self.stage().name(),
            self.serial,
            if done { self.kind } else { "" },
            if done {
                self.text.clone()
            } else {
                String::new()
            },
            self.speak_replies,
            self.level,
            if done {
                self.preview.clone()
            } else {
                String::new()
            },
            self.handsfree(),
            // The model answering this turn, empty for the local one.
            if done {
                String::new()
            } else {
                self.route.clone()
            },
        )
    }

    pub fn answered_by(&mut self, route: &str) {
        self.route = route.to_owned();
    }

    pub fn handsfree(&self) -> bool {
        self.standby.is_some()
    }

    /// The pending spoken task, taken once. Mute, stop and other closes discard it.
    pub fn take_task(&mut self) -> Option<String> {
        self.task.take()
    }

    pub fn watchdog(&self) -> (Stage, Option<Instant>) {
        (self.stage(), self.standby)
    }

    pub fn dismiss(&mut self) {
        if !self.handsfree() {
            self.mute();
        }
    }

    fn clear_feedback(&mut self) {
        self.level = None;
        self.preview.clear();
        self.expires = None;
    }

    pub fn idle(&self) -> bool {
        self.stage() == Stage::Off && !self.stopped
    }

    /// Starts one worker turn if the device is free. `start` gets the turn's serial.
    #[cfg(test)]
    pub fn begin(&mut self, start: impl FnOnce(u32) -> Option<ChildStdin>) -> Option<u32> {
        self.start(false, start)
    }

    pub fn start(
        &mut self,
        handsfree: bool,
        start: impl FnOnce(u32) -> Option<ChildStdin>,
    ) -> Option<u32> {
        if !self.idle() {
            return None;
        }
        self.serial += 1;
        self.route.clear();
        self.kind = "";
        self.text.clear();
        self.clear_feedback();
        self.pipe = start(self.serial);
        if self.pipe.is_some() {
            self.standby = handsfree.then(Instant::now);
            self.stage = Some(Stage::Opening);
            Some(self.serial)
        } else {
            self.kind = "notice";
            self.text = "Voice could not start. Reopen JARVIS and try again.".into();
            None
        }
    }

    /// Applies one worker line. Output of an old, muted or stopped turn is ignored.
    pub fn update(&mut self, serial: u32, line: &str) {
        if serial != self.serial || self.pipe.is_none() || self.stage() == Stage::Closing {
            return;
        }
        match parse(line) {
            // A spoken app task is held for the host to plan once. It is never a result.
            Some(("task", request)) if self.task.is_none() => {
                self.task = Some(request.to_owned());
            }
            Some(("task", _)) => self.close(),
            Some(("heard" | "question" | "reply", _)) if self.handsfree() => self.close(),
            Some(("stage", name)) => {
                if name == "wake" && self.handsfree() {
                    self.standby = Some(Instant::now());
                }
                self.level = None;
                self.stage = Some(match name {
                    "wake" => Stage::Wake,
                    "listening" => Stage::Listening,
                    "transcribing" => Stage::Transcribing,
                    "looking" => Stage::Looking,
                    "speaking" => Stage::Speaking,
                    _ => Stage::Opening,
                })
            }
            Some(("level", value))
                if matches!(self.stage(), Stage::Wake | Stage::Listening)
                    && self.kind.is_empty() =>
            {
                self.level = value.parse().ok();
            }
            Some(("heard", value))
                if self.kind.is_empty()
                    && self.preview.is_empty()
                    && matches!(
                        self.stage(),
                        Stage::Wake | Stage::Listening | Stage::Transcribing | Stage::Looking
                    ) =>
            {
                self.preview = value.to_owned();
            }
            Some(("level" | "heard", _)) => self.close(),
            Some((kind, text)) if self.kind.is_empty() => {
                self.kind = kind;
                self.text = text.to_owned();
            }
            _ => self.close(),
        }
    }

    /// Only a successful, uncancelled worker may publish a transcript.
    pub fn ended(&mut self, serial: u32, success: bool) {
        if serial != self.serial || self.stage() == Stage::Off {
            return;
        }
        let last = self.stage();
        self.standby = None;
        self.pipe = None;
        self.stage = Some(Stage::Off);
        self.level = None;
        if success && matches!(self.kind, "notice" | "reply") && !self.preview.is_empty() {
            self.expires = Some(Instant::now() + Duration::from_secs(8));
        } else {
            self.clear_feedback();
        }
        if !success {
            // The last stage is known, but the underlying device or runtime error is not.
            self.text = match last {
                Stage::Opening => "Voice stopped during startup. Try again or reopen JARVIS.",
                Stage::Wake | Stage::Listening => {
                    "Listening stopped. Check your Windows microphone input and press Talk again."
                }
                Stage::Transcribing => {
                    "Transcription stopped. Press Talk for a shorter question or type it instead."
                }
                Stage::Looking => "Looking stopped. Bring the window to the front and try again.",
                Stage::Speaking => {
                    "Playback stopped. Check your Windows speaker output and volume."
                }
                Stage::Off | Stage::Closing => return,
            }
            .into();
            self.kind = "notice";
        }
    }

    // Dropping the only write end signals EOF to the worker's cancellation watcher.
    fn close(&mut self) {
        self.standby = None;
        self.task = None;
        self.kind = "";
        self.text.clear();
        self.clear_feedback();
        if self.pipe.take().is_some() {
            self.stage = Some(Stage::Closing);
        }
    }

    pub fn mute(&mut self) {
        self.close();
    }

    /// Latched until restart, like the assistant's own stop.
    pub fn stop(&mut self) {
        self.close();
        self.stopped = true;
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::process::{Command, Stdio};

    // A real pipe write end, from a short-lived child that only waits for stdin to close.
    fn pipe() -> ChildStdin {
        Command::new("cmd")
            .args(["/C", "more"])
            .stdin(Stdio::piped())
            .stdout(Stdio::null())
            .spawn()
            .unwrap()
            .stdin
            .take()
            .unwrap()
    }

    #[test]
    fn failed_turns_explain_the_last_stage_without_releasing_pending_text() {
        let mut v = Voice::default();
        for (stage, guidance) in [
            ("opening", "startup"),
            ("wake", "microphone"),
            ("listening", "microphone"),
            ("transcribing", "shorter question"),
            ("looking", "window"),
            ("speaking", "speaker"),
        ] {
            let id = v.begin(|_| Some(pipe())).unwrap();
            v.update(id, &format!("stage {stage}"));
            v.update(id, "question private");
            v.ended(id, false);
            let (state, _, kind, message, ..) = v.snapshot();
            assert_eq!((state, kind), ("off", "notice"));
            assert!(message.contains(guidance));
            assert!(!message.contains("private"));
            assert!(v.idle());
        }
        let id = v.begin(|_| Some(pipe())).unwrap();
        assert_eq!(v.snapshot().3, "");
        v.update(id, "notice Microphone input stopped.");
        v.ended(id, true);
        assert_eq!(v.snapshot().3, "Microphone input stopped.");
    }

    #[test]
    fn meter_and_preview_follow_the_current_turn_only() {
        let mut v = Voice::default();
        for exit in ["ok", "failed", "muted"] {
            let id = v.begin(|_| Some(pipe())).unwrap();
            v.update(id, "stage listening");
            v.update(id, "level 72");
            v.update(id + 1, "level 90");
            assert_eq!(v.snapshot().5, Some(72));
            v.update(id, "stage transcribing");
            assert_eq!(v.snapshot().5, None);
            v.update(id, "heard private");
            v.update(id, "notice Try again");
            assert_eq!(v.snapshot().6, "");
            if exit == "muted" {
                v.mute();
            }
            v.ended(id, exit != "failed");
            if exit == "ok" {
                assert_eq!(v.snapshot().6, "private");
                v.expires = Some(Instant::now());
            }
            assert_eq!(v.snapshot().6, "");
        }
        let id = v.begin(|_| Some(pipe())).unwrap();
        v.update(id, "level 1");
        assert_eq!(v.stage(), Stage::Closing);
    }

    #[test]
    fn only_explicit_handsfree_survives_dismissal_and_renews_the_watchdog() {
        let mut v = Voice::default();
        let id = v.begin(|_| Some(pipe())).unwrap();
        v.dismiss();
        assert_eq!(v.stage(), Stage::Closing);
        v.ended(id, true);
        let id = v.start(true, |_| Some(pipe())).unwrap();
        v.update(id, "stage wake");
        let before = v.watchdog();
        assert!(v.snapshot().7);
        v.update(id, "level 17");
        assert_eq!(v.snapshot().5, Some(17));
        assert_eq!(v.watchdog(), before);
        v.dismiss();
        assert_eq!(v.watchdog(), before);
        assert!(v.begin(|_| panic!("second mic")).is_none());
        v.update(id, "stage speaking");
        assert_eq!(v.watchdog().1, before.1);
        v.mute();
        v.update(id, "stage wake");
        assert_eq!(v.watchdog(), (Stage::Closing, None));
        v.ended(id, true);
        assert!(v.idle());
        for line in [
            "question private",
            "heard private",
            "reply private",
            "level 55",
        ] {
            let id = v.start(true, |_| Some(pipe())).unwrap();
            v.update(id, line);
            assert_eq!(v.watchdog(), (Stage::Closing, None));
            v.ended(id, false);
            assert_eq!(v.snapshot().3, "");
        }
        let id = v.start(true, |_| Some(pipe())).unwrap();
        v.stop();
        v.ended(id, false);
        assert!(!v.handsfree() && !v.idle());
    }

    #[test]
    fn protocol_is_an_allowlist() {
        assert_eq!(parse("stage wake"), Some(("stage", "wake")));
        assert_eq!(parse("stage transcribing"), Some(("stage", "transcribing")));
        assert_eq!(parse("question How far?"), Some(("question", "How far?")));
        for line in [
            "level 101",
            "level +1",
            "level abc",
            "heard ",
            "stage recording",
            "question",
            "question ",
            "run notepad",
            "reply a\u{7}b",
            "STAGE wake",
        ] {
            assert_eq!(parse(line), None, "{line}");
        }
        assert_eq!(parse(&format!("notice {}", "x".repeat(1025))), None);
    }

    #[test]
    fn one_turn_reports_its_result_and_closes() {
        let mut v = Voice::default();
        assert_eq!(v.snapshot().0, "off");
        let id = v.begin(|_| Some(pipe())).unwrap();
        assert!(v.begin(|_| panic!("second turn")).is_none());
        v.update(id, "stage wake");
        assert_eq!(v.snapshot().0, "wake");
        v.update(id, "question How many days are in a week");
        v.update(id + 1, "question forged");
        v.ended(id, true);
        assert_eq!(
            v.snapshot(),
            (
                "off",
                id,
                "question",
                "How many days are in a week".into(),
                false,
                None,
                String::new(),
                false,
                String::new()
            )
        );
        assert!(v.idle());
        // The model in use is shown only while its turn is live.
        let id = v.start(true, |_| Some(pipe())).unwrap();
        v.answered_by("openai/test");
        assert_eq!(v.snapshot().8, "openai/test");
        v.mute();
        v.ended(id, true);
        assert_eq!(v.snapshot().8, "");
        v.begin(|_| Some(pipe())).unwrap();
        assert_eq!(v.snapshot().8, "");
    }

    #[test]
    fn transcribing_is_shown_after_the_microphone_read() {
        let mut v = Voice::default();
        let id = v.begin(|_| Some(pipe())).unwrap();
        v.update(id, "stage listening");
        v.update(id, "stage transcribing");
        assert_eq!(v.snapshot().0, "transcribing");
        v.mute();
        assert_eq!(v.snapshot().0, "closing");
    }

    #[test]
    fn a_spoken_task_is_taken_once_and_never_becomes_a_result() {
        let mut v = Voice::default();
        let id = v.start(true, |_| Some(pipe())).unwrap();
        v.update(id, "stage wake");
        v.update(id, "task open Notepad and type hello");
        // Hands-free stays on: a task is not transcript content.
        assert!(v.handsfree());
        assert_eq!(v.take_task().as_deref(), Some("open Notepad and type hello"));
        assert_eq!(v.take_task(), None);
        assert_eq!(v.snapshot().2, "");
        // A second task before the first is taken closes the worker.
        v.update(id, "task open Calculator");
        v.update(id, "task open Paint");
        assert_eq!(v.stage(), Stage::Closing);
        assert_eq!(v.take_task(), None);
        v.ended(id, true);
        // Mute discards a task that was not taken yet, and late lines are ignored.
        let id = v.begin(|_| Some(pipe())).unwrap();
        v.update(id, "task open Notepad");
        v.mute();
        assert_eq!(v.take_task(), None);
        v.update(id, "task open Notepad");
        assert_eq!(v.take_task(), None);
        assert_eq!(parse(&format!("task {}", "x".repeat(513))), None);
    }

    #[test]
    fn a_look_shows_looking_and_keeps_its_preview_and_reply() {
        let mut v = Voice::default();
        let id = v.begin(|_| Some(pipe())).unwrap();
        for line in [
            "stage listening",
            "stage transcribing",
            "stage speaking",
            "stage looking",
        ] {
            v.update(id, line);
        }
        assert_eq!(v.snapshot().0, "looking");
        v.update(id, "heard look at my screen");
        v.update(id, "reply A text editor.");
        v.update(id, "stage speaking");
        v.ended(id, true);
        let snapshot = v.snapshot();
        assert_eq!((snapshot.2, snapshot.3.as_str()), ("reply", "A text editor."));
        assert_eq!(snapshot.6, "look at my screen");
    }

    #[test]
    fn mute_closes_and_ignores_late_output() {
        let mut v = Voice::default();
        let id = v.begin(|_| Some(pipe())).unwrap();
        v.update(id, "stage listening");
        v.mute();
        assert_eq!(v.snapshot().0, "closing");
        assert!(v.begin(|_| panic!("device still closing")).is_none());
        v.update(id, "question too late");
        v.ended(id, false);
        assert_eq!(v.snapshot().0, "off");
        assert_eq!(v.snapshot().2, "");
    }

    #[test]
    fn only_a_clean_exit_releases_a_question() {
        let mut v = Voice::default();
        for cancel in [true, false] {
            let id = v.begin(|_| Some(pipe())).unwrap();
            v.update(id, "question private");
            assert_eq!(v.snapshot().3, "");
            if cancel {
                v.mute();
            }
            v.ended(id, cancel);
            assert_ne!(v.snapshot().2, "question");
            assert!(!v.snapshot().3.contains("private"));
            assert!(v.idle());
        }
        let id = v.begin(|_| Some(pipe())).unwrap();
        v.update(id, "question recovered");
        v.ended(id - 1, false);
        v.ended(id, true);
        assert_eq!(v.snapshot().3, "recovered");
        v.stop();
        assert_eq!(v.snapshot().3, "");
    }

    #[test]
    fn unknown_output_closes_the_turn() {
        let mut v = Voice::default();
        let id = v.begin(|_| Some(pipe())).unwrap();
        v.update(id, "click submit");
        assert_eq!(v.snapshot().0, "closing");
        v.ended(id, false);
        assert_eq!(v.snapshot().2, "");
    }

    #[test]
    fn stop_is_latched_and_failures_explain() {
        let mut v = Voice::default();
        assert!(v.begin(|_| None).is_none());
        assert_eq!(v.snapshot().2, "notice");
        let id = v.begin(|_| Some(pipe())).unwrap();
        v.ended(id, false);
        assert_eq!(v.snapshot().2, "notice");
        v.stop();
        assert!(!v.idle());
        assert!(v.begin(|_| panic!("stopped")).is_none());
    }
}
