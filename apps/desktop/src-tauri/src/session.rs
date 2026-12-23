use std::process::ChildStdin;
use std::time::{Duration, Instant};

#[derive(Default)]
enum Turn {
    #[default]
    Ready,
    Review(String, Instant),
    Running(ChildStdin, Instant),
    Answer(String),
    Failed,
    Stopped,
    Unavailable,
}

#[derive(Default)]
pub struct Session {
    serial: u32,
    pub route: String,
    turn: Turn,
}

/// Shape check only. The worker maps the provider to a fixed address and validates the model.
pub fn route_ok(route: &str) -> bool {
    route.len() <= 150
        && route.contains('/')
        && route
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"._-/:".contains(&b))
}

impl Session {
    fn expire(&mut self) {
        match &self.turn {
            Turn::Review(_, end) | Turn::Running(_, end) if Instant::now() >= *end => {
                self.turn = Turn::Failed
            }
            _ => {}
        }
    }

    pub fn snapshot(&mut self) -> (&'static str, u32, String) {
        self.expire();
        let (phase, text) = match &self.turn {
            Turn::Ready => ("ready", ""),
            Turn::Review(text, _) => ("review", text.as_str()),
            Turn::Running(pipe, _) => {
                let _ = pipe;
                ("running", "")
            }
            Turn::Answer(text) => ("answer", text.as_str()),
            Turn::Failed => ("failed", ""),
            Turn::Stopped => ("stopped", ""),
            Turn::Unavailable => ("unavailable", ""),
        };
        (phase, self.serial, text.to_owned())
    }

    #[cfg(test)]
    pub fn propose(&mut self, question: String) -> bool {
        self.propose_to(question, String::new())
    }

    pub fn propose_to(&mut self, question: String, route: String) -> bool {
        if !route.is_empty() && !route_ok(&route) {
            return false;
        }
        self.expire();
        if !matches!(self.turn, Turn::Ready | Turn::Answer(_) | Turn::Failed)
            || question.trim().is_empty()
            || question.len() > 1024
            || question.chars().any(char::is_control)
        {
            return false;
        }
        self.route = route;
        self.serial += 1;
        self.turn = Turn::Review(question, Instant::now() + Duration::from_secs(30));
        true
    }

    pub fn decide(
        &mut self,
        serial: u32,
        approve: bool,
        send: impl FnOnce(&str) -> Option<ChildStdin>,
    ) {
        self.expire();
        if self.serial != serial {
            return;
        }
        if let Turn::Review(question, _) = &self.turn {
            self.turn = if !approve {
                Turn::Ready
            } else {
                match send(question) {
                    Some(pipe) => Turn::Running(pipe, Instant::now() + Duration::from_secs(95)),
                    None => Turn::Failed,
                }
            };
        }
    }

    pub fn finish(&mut self, serial: u32, reply: Option<String>) {
        self.expire();
        if serial == self.serial && matches!(self.turn, Turn::Running(..)) {
            self.turn = match reply {
                Some(text) if !text.trim().is_empty() => Turn::Answer(text),
                _ => Turn::Failed,
            };
        }
    }

    // Dropping the only write end signals EOF to the Python cancellation watcher.
    pub fn clear(&mut self) {
        if !matches!(self.turn, Turn::Stopped | Turn::Unavailable) {
            self.turn = Turn::Ready;
        }
    }
    pub fn stop(&mut self) {
        self.turn = Turn::Stopped;
    }
    // The installed data could not be prepared. Only a restart after repair leaves this state.
    pub fn unavailable(&mut self) {
        self.turn = Turn::Unavailable;
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn binds_destination_at_review() {
        let mut s = Session::default();
        assert!(!s.propose_to("test".into(), "openai/test\nother".into()));
        assert!(route_ok("openrouter/org/model:free"));
        for bad in ["", "openai", "openai/a b", "openai/a\nspeak x"] {
            assert!(!route_ok(bad), "{bad}");
        }
        assert!(s.propose_to("test".into(), "openai/test".into()));
        assert!(!s.propose_to("changed".into(), "gemini/test".into()));
        assert_eq!(s.route, "openai/test");
        s.decide(1, false, |_| panic!());
        assert!(s.propose("local".into()));
        assert!(s.route.is_empty());
    }

    #[test]
    fn exact_single_use_review() {
        let mut s = Session::default();
        assert!(s.propose("hello".into()));
        assert!(!s.propose("changed".into()));
        s.decide(9, true, |_| panic!());
        s.decide(1, false, |_| panic!());
        assert_eq!(s.snapshot().0, "ready");
        assert!(s.propose("other".into()));
        s.decide(1, true, |_| panic!());
        s.decide(2, true, |q| {
            assert_eq!(q, "other");
            None
        });
        assert_eq!(s.snapshot().0, "failed");
        s.decide(2, true, |_| panic!());
    }
    #[test]
    fn stop_is_latched_and_expiry_denies() {
        let mut s = Session::default();
        s.turn = Turn::Review("expired".into(), Instant::now());
        s.decide(0, true, |_| panic!());
        assert_eq!(s.snapshot().0, "failed");
        assert!(s.propose("pending".into()));
        s.stop();
        s.clear();
        s.decide(1, true, |_| panic!());
        s.finish(1, Some("late".into()));
        assert!(!s.propose("replay".into()));
        assert_eq!(s.snapshot().0, "stopped");
    }
    #[test]
    fn unavailable_is_kept_until_restart() {
        let mut s = Session::default();
        s.unavailable();
        s.clear();
        assert!(!s.propose("question".into()));
        assert_eq!(s.snapshot().0, "unavailable");
        s.stop();
        assert_eq!(s.snapshot().0, "stopped");
    }
    #[test]
    fn validates_and_dismisses() {
        let mut s = Session::default();
        for q in [" ".to_string(), "a\nb".into(), "é".repeat(513)] {
            assert!(!s.propose(q));
        }
        assert!(s.propose("private".into()));
        s.clear();
        s.decide(1, true, |_| panic!());
        assert!(s.snapshot().2.is_empty());
    }
}
