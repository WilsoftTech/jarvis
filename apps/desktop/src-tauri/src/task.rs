//! One application-control task: a plan of at most ten steps, each approved here, one at a time.
//!
//! The host holds the only approval path. A step's review expires after 30 seconds and can be
//! decided once. Worker output is an allowlist of short lines; anything else ends the task.
//! Closing the worker's stdin cancels the task, and its later output is ignored.
use std::io::Write;
use std::process::ChildStdin;
use std::time::{Duration, Instant};

const MAX_STEPS: usize = 10;
const REVIEW: Duration = Duration::from_secs(30);

#[derive(Clone, Copy, PartialEq, Debug)]
enum Stage {
    Off,
    Planning,
    Running,
    Closing,
}

pub struct Step {
    text: String,
    status: &'static str,
    note: String,
}

#[derive(Default)]
pub struct Task {
    serial: u32,
    stage: Option<Stage>,
    pipe: Option<ChildStdin>,
    steps: Vec<Step>,
    review: Option<(usize, Instant)>,
    outcome: String,
    stopped: bool,
}

pub type Snapshot = (
    &'static str,
    u32,
    Vec<(String, &'static str, String)>,
    u32,
    String,
);

fn text_ok(text: &str) -> bool {
    // A review line carries up to 256 typed characters in full, so allow 2 KiB.
    !text.is_empty() && text.len() <= 2048 && !text.chars().any(char::is_control)
}

pub fn request_ok(request: &str) -> bool {
    !request.trim().is_empty() && request.len() <= 512 && !request.chars().any(char::is_control)
}

impl Task {
    fn stage(&self) -> Stage {
        self.stage.unwrap_or(Stage::Off)
    }

    fn expire(&mut self) {
        if let Some((index, until)) = self.review {
            if Instant::now() >= until {
                self.steps[index - 1].status = "expired";
                self.review = None;
                self.outcome = "The review expired, so the task stopped.".into();
                self.close();
            }
        }
    }

    /// (stage, serial, steps as (text, status, note), step under review or 0, outcome).
    pub fn snapshot(&mut self) -> Snapshot {
        self.expire();
        let stage = match self.stage() {
            Stage::Off => "off",
            Stage::Planning => "planning",
            Stage::Running => "running",
            Stage::Closing => "closing",
        };
        let steps = self
            .steps
            .iter()
            .map(|s| (s.text.clone(), s.status, s.note.clone()))
            .collect();
        let review = self.review.map_or(0, |(index, _)| index as u32);
        (stage, self.serial, steps, review, self.outcome.clone())
    }

    pub fn idle(&self) -> bool {
        self.stage() == Stage::Off && !self.stopped
    }

    /// Starts one task with a fixed request. `start` gets the task's serial.
    pub fn begin(&mut self, start: impl FnOnce(u32) -> Option<ChildStdin>) -> Option<u32> {
        if !self.idle() {
            return None;
        }
        self.serial += 1;
        self.steps.clear();
        self.review = None;
        self.outcome.clear();
        self.pipe = start(self.serial);
        if self.pipe.is_some() {
            self.stage = Some(Stage::Planning);
            Some(self.serial)
        } else {
            self.outcome = "App control is unavailable. Check the backend setup.".into();
            None
        }
    }

    fn apply(&mut self, line: &str) -> Option<()> {
        let (event, rest) = line.split_once(' ')?;
        let number = |rest: &str| -> Option<(usize, String)> {
            let (n, text) = rest.split_once(' ')?;
            let n: usize = n.parse().ok()?;
            text_ok(text).then(|| (n, text.to_owned()))
        };
        match event {
            "stage" if rest == "planning" => self.stage = Some(Stage::Planning),
            "step" => {
                let (n, text) = number(rest)?;
                if n != self.steps.len() + 1 || n > MAX_STEPS || self.review.is_some() {
                    return None;
                }
                self.steps.push(Step {
                    text,
                    status: "waiting",
                    note: String::new(),
                });
                self.stage = Some(Stage::Running);
            }
            "review" => {
                let (n, text) = number(rest)?;
                // Steps run in order: every earlier step must have succeeded.
                if self
                    .steps
                    .iter()
                    .take(n.checked_sub(1)?)
                    .any(|s| s.status != "ok")
                {
                    return None;
                }
                let step = self.steps.get_mut(n.checked_sub(1)?)?;
                if step.status != "waiting" || self.review.is_some() {
                    return None;
                }
                // The review shows the step in full, even where the plan list shortened it.
                step.text = text;
                step.status = "review";
                self.review = Some((n, Instant::now() + REVIEW));
            }
            "result" => {
                let (n, text) = number(rest)?;
                let (status, note) = text.split_once(' ')?;
                let status = ["ok", "failed", "declined"]
                    .into_iter()
                    .find(|s| *s == status)?;
                let step = self.steps.get_mut(n.checked_sub(1)?)?;
                if !matches!(step.status, "running" | "waiting" | "review") {
                    return None;
                }
                if self.review.is_some_and(|(i, _)| i == n) {
                    self.review = None;
                }
                step.status = status;
                step.note = note.to_owned();
            }
            "done" | "notice" if text_ok(rest) => self.outcome = rest.to_owned(),
            _ => return None,
        }
        Some(())
    }

    /// Applies one worker line. Output of an old or cancelled task is ignored.
    pub fn update(&mut self, serial: u32, line: &str) {
        self.expire();
        if serial != self.serial || self.pipe.is_none() || self.stage() == Stage::Closing {
            return;
        }
        if self.apply(line).is_none() {
            self.outcome = "The task sent something unexpected and was stopped.".into();
            self.close();
        }
    }

    /// The operator's decision on the step under review. Anything else is ignored.
    pub fn decide(&mut self, index: u32, approve: bool) -> bool {
        self.expire();
        let Some((current, _)) = self.review else {
            return false;
        };
        if current != index as usize {
            return false;
        }
        self.review = None;
        let word = if approve { "approve" } else { "decline" };
        let sent = self
            .pipe
            .as_mut()
            .is_some_and(|pipe| writeln!(pipe, "{word} {index}").is_ok());
        if !sent {
            self.close();
            return false;
        }
        // The worker's result line sets the final status.
        self.steps[current - 1].status = "running";
        true
    }

    pub fn ended(&mut self, serial: u32) {
        if serial != self.serial {
            return;
        }
        self.pipe = None;
        self.review = None;
        self.stage = Some(Stage::Off);
        for step in &mut self.steps {
            if matches!(step.status, "running" | "review") {
                step.status = "stopped";
            }
        }
        if self.outcome.is_empty() {
            self.outcome = "The task ended.".into();
        }
    }

    // Dropping the only write end signals EOF to the worker, which cancels the task.
    fn close(&mut self) {
        self.review = None;
        if self.pipe.take().is_some() {
            self.stage = Some(Stage::Closing);
        }
    }

    pub fn cancel(&mut self) {
        if self.pipe.is_some() && self.outcome.is_empty() {
            self.outcome = "Task stopped.".into();
        }
        self.close();
    }

    /// Hides a finished task from the panel.
    pub fn clear(&mut self) {
        if self.stage() == Stage::Off {
            self.steps.clear();
            self.outcome.clear();
        }
    }

    /// Latched until restart, like the assistant's own stop.
    pub fn stop(&mut self) {
        if self.pipe.is_some() {
            self.outcome = "Emergency stop. Check the app for partial effects.".into();
        }
        self.close();
        self.stopped = true;
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::process::{Command, Stdio};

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

    fn planned(t: &mut Task) -> u32 {
        let id = t.begin(|_| Some(pipe())).unwrap();
        for line in [
            "stage planning",
            "step 1 Open Notepad",
            "step 2 Type “hi” into Notepad",
        ] {
            t.update(id, line);
        }
        id
    }

    #[test]
    fn each_step_is_decided_once_and_only_while_under_review() {
        let mut t = Task::default();
        let id = planned(&mut t);
        assert!(!t.decide(1, true), "nothing is under review yet");
        t.update(id, "review 1 Open Notepad");
        assert_eq!(t.snapshot().3, 1);
        assert!(!t.decide(2, true), "only the step under review");
        assert!(t.decide(1, true));
        assert!(!t.decide(1, true), "single use");
        t.update(id, "result 1 ok Notepad opened in a new window.");
        let long = format!("review 2 Type “{}” into Notepad", "x".repeat(256));
        t.update(id, &long);
        assert_eq!(
            t.snapshot().2[1].0,
            long["review 2 ".len()..],
            "shown in full"
        );
        assert!(t.decide(2, false));
        t.update(id, "result 2 declined Not run.");
        t.update(id, "done Stopped at your request.");
        t.ended(id);
        let (stage, _, steps, review, outcome) = t.snapshot();
        assert_eq!((stage, review), ("off", 0));
        assert_eq!(steps[0].1, "ok");
        assert_eq!(steps[1].1, "declined");
        assert_eq!(outcome, "Stopped at your request.");
    }

    #[test]
    fn worker_cannot_skip_ahead_or_forge() {
        for line in [
            "step 4 Skipped a number",
            "review 2 Before step 1",
            "approve 1",
            "result 1 approved yes",
            "step 1 a\u{7}b",
        ] {
            let mut t = Task::default();
            let id = planned(&mut t);
            t.update(id, line);
            assert_eq!(t.snapshot().0, "closing", "{line}");
        }
        let mut t = Task::default();
        let id = t.begin(|_| Some(pipe())).unwrap();
        for n in 1..=11 {
            t.update(id, &format!("step {n} Step"));
        }
        assert_eq!(t.snapshot().0, "closing", "at most ten steps");
    }

    #[test]
    fn reviews_expire_and_cancel_the_task() {
        let mut t = Task::default();
        let id = planned(&mut t);
        t.update(id, "review 1 Open Notepad");
        t.review = Some((1, Instant::now()));
        assert!(!t.decide(1, true));
        let (stage, _, steps, _, outcome) = t.snapshot();
        assert_eq!(stage, "closing");
        assert_eq!(steps[0].1, "expired");
        assert!(outcome.contains("expired"));
        t.update(id, "result 1 ok late");
        assert_eq!(t.snapshot().2[0].1, "expired");
    }

    #[test]
    fn stop_and_cancel() {
        let mut t = Task::default();
        let id = planned(&mut t);
        t.update(id, "review 1 Open Notepad");
        t.cancel();
        assert!(!t.decide(1, true));
        t.ended(id);
        assert!(t.idle());
        t.clear();
        assert!(t.snapshot().2.is_empty());
        t.stop();
        assert!(t.begin(|_| panic!("stopped")).is_none());
        assert!(request_ok("open notepad"));
        assert!(!request_ok("a\nb") && !request_ok(" ") && !request_ok(&"x".repeat(513)));
    }
}
