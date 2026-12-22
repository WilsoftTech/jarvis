//! Each voice turn owns one non-inheritable job. Closing it also stops SAPI children.
use crate::voice::Stage;
use std::{
    io::{BufRead, BufReader, Read},
    os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle},
    process::Child,
    ptr::null,
    thread,
    time::{Duration, Instant},
};
use windows_sys::Win32::System::JobObjects::{
    AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
    SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
};

/// Only complete, bounded event streams may supply a result.
pub fn read_events(output: impl Read, handsfree: bool, mut update: impl FnMut(&str)) -> bool {
    let mut reader = BufReader::new(output);
    let mut remaining = 65536;
    let mut line = String::new();
    loop {
        line.clear();
        match reader.by_ref().take(65537).read_line(&mut line) {
            Ok(0) => return true,
            Ok(n) if n <= remaining && line.ends_with('\n') => {
                remaining -= n;
                if handsfree && line == "stage wake\n" {
                    remaining = 65536;
                }
                update(&line[..n - 1]);
            }
            _ => return false,
        }
    }
}

fn job_for(child: &Child) -> Option<OwnedHandle> {
    // SAFETY: unnamed job with default security. Only OwnedHandle closes the returned handle.
    let raw = unsafe { CreateJobObjectW(null(), null()) };
    if raw.is_null() {
        return None;
    }
    let job = unsafe { OwnedHandle::from_raw_handle(raw) };
    let mut limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    // SAFETY: limits has the matching Win32 layout and both handles remain alive for the calls.
    unsafe {
        if SetInformationJobObject(
            raw,
            JobObjectExtendedLimitInformation,
            std::ptr::from_ref(&limits).cast(),
            size_of_val(&limits) as u32,
        ) == 0
            || AssignProcessToJobObject(raw, child.as_raw_handle()) == 0
        {
            return None;
        }
    }
    Some(job)
}

/// Fail closed before sending any request to the worker.
pub fn attach(child: &mut Child) -> Option<OwnedHandle> {
    let job = job_for(child);
    if job.is_none() {
        let _ = child.kill();
        let _ = child.wait();
    }
    job
}

// A turn that looked at a window may run longer overall: vision is slow on a CPU.
fn expired(stage: Stage, elapsed: Duration, total: Duration, looked: bool) -> bool {
    let seconds = match stage {
        Stage::Off | Stage::Closing => return true,
        Stage::Opening => 18,
        Stage::Wake | Stage::Listening | Stage::Transcribing => 30,
        Stage::Speaking => 40,
        Stage::Looking => 120,
    };
    let cap = if looked { 240 } else { 120 };
    elapsed >= Duration::from_secs(seconds) || total >= Duration::from_secs(cap)
}

pub fn supervise(
    mut child: Child,
    job: OwnedHandle,
    stage: impl Fn() -> (Stage, Option<Instant>),
) -> bool {
    let mut start = Instant::now();
    let mut since = start;
    let mut last = Stage::Opening;
    let mut looked = false;
    loop {
        match child.try_wait() {
            Ok(Some(status)) => return status.success(),
            Err(_) => break,
            Ok(None) => {}
        }
        let (current, standby) = stage();
        // Only a live, explicitly enabled wake recognizer can renew the session.
        if let Some(beat) = standby.filter(|t| *t > start) {
            start = beat;
            since = beat;
            looked = false;
        }
        if current != last {
            last = current;
            since = Instant::now();
        }
        looked |= current == Stage::Looking;
        if expired(current, since.elapsed(), start.elapsed(), looked) {
            break;
        }
        thread::sleep(Duration::from_millis(15));
    }
    drop(job);
    let _ = child.wait();
    false
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::process::{Command, Stdio};

    #[test]
    fn truncated_or_oversized_events_fail_the_turn() {
        let mut lines = Vec::new();
        assert!(!read_events(
            &b"stage wake\nquestion partial"[..],
            false,
            |line| { lines.push(line.to_owned()) }
        ));
        assert_eq!(lines, ["stage wake"]);
        assert!(!read_events(
            "stage wake\n".repeat(6000).as_bytes(),
            false,
            |_| {}
        ));
        assert!(read_events(
            "stage wake\n".repeat(6000).as_bytes(),
            true,
            |_| {}
        ));
        assert!(!read_events(
            "stage listening\n".repeat(6000).as_bytes(),
            true,
            |_| {}
        ));
        assert!(read_events(&b"question complete\n"[..], false, |_| {}));
    }

    #[test]
    fn limits_cover_open_read_decode_playback_and_repeated_stages() {
        for (stage, limit) in [
            (Stage::Opening, 18),
            (Stage::Wake, 30),
            (Stage::Listening, 30),
            (Stage::Transcribing, 30),
            (Stage::Speaking, 40),
        ] {
            assert!(!expired(
                stage,
                Duration::from_secs(limit - 1),
                Duration::from_secs(119),
                false
            ));
            assert!(expired(
                stage,
                Duration::from_secs(limit),
                Duration::from_secs(limit),
                false
            ));
            assert!(expired(stage, Duration::ZERO, Duration::from_secs(120), false));
        }
        assert!(expired(Stage::Closing, Duration::ZERO, Duration::ZERO, false));
    }

    #[test]
    fn only_a_turn_that_looked_gets_the_longer_limits() {
        let s = Duration::from_secs;
        assert!(!expired(Stage::Looking, s(119), s(200), true));
        assert!(expired(Stage::Looking, s(120), s(120), true));
        assert!(expired(Stage::Speaking, s(0), s(240), true));
        assert!(!expired(Stage::Speaking, s(10), s(200), true));
        // Without a looking stage the usual 120-second total still applies.
        assert!(expired(Stage::Speaking, s(10), s(120), false));
    }

    #[test]
    fn closing_reaps_a_worker_even_with_stdin_still_open() {
        let mut child = Command::new("more.com")
            .stdin(Stdio::piped())
            .stdout(Stdio::null())
            .spawn()
            .unwrap();
        let _input = child.stdin.take().unwrap();
        let job = attach(&mut child).expect("voice job");
        assert!(child.try_wait().unwrap().is_none());
        let start = Instant::now();
        assert!(!supervise(child, job, || (Stage::Closing, None)));
        assert!(start.elapsed() < Duration::from_secs(2));
    }
}
