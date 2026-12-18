# Phase 13 · Proactive automation

**Implementation · 100% complete** for operator-approved reminders and read-only workspace checks. They run on a schedule or when a file changes, while a runner you start in a terminal is active.

## What a job can do

A job is one action plus one trigger. The actions form a typed allowlist. None of them changes files, controls the desktop, calls a connector or contacts the model.

| Action | Effect |
|---|---|
| `notify` | Shows a reminder message of up to 200 characters. Text that looks like a credential or card number is refused. |
| `search_count` | Counts literal matches in one approved workspace with the Phase 12 search, then shows the count. |

| Trigger | Meaning |
|---|---|
| `--at "YYYY-MM-DD HH:MM[:SS]"` | Once, at a local time within a year |
| `--every MINUTES` | Repeats every 5 minutes to 7 days |
| `--daily HH:MM` | Every day at a local time |
| `--on-change PATH` | When a file in `--workspace` changes, appears or disappears. At most once every 5 minutes |

Unattended changes are not supported. Phase 12 approval needs a person at the terminal within 30 seconds of a review, and a background job cannot meet that.

## Approval and permission

`add` and `grant` show a review through the shared `ToolGate` and need `APPLY` typed at an interactive terminal. The approval is stored as a digest of the job's name, action, arguments and trigger. Before every run the runner rebuilds that digest from the stored job and compares it. A job edited outside review, or one whose permission was revoked, is recorded as `denied` when it falls due and is not run. A denied once job is finished. `grant` restores a revoked open job after a new review.

Workspace folders and watched paths are revalidated through the Phase 12 workspace on every run. A folder that was removed or a path that became a link is denied. A file trigger whose permission is revoked is not read at all.

## Running exactly once

Each run is claimed before any work by inserting a row keyed by job and due time, in the same SQLite transaction that advances the schedule. The key is unique, so an occurrence can be claimed only once, even across restarts. If the process stops between the claim and the result, the next runner marks that claim `interrupted` and never dispatches it again. Execution is at most once.

Missed occurrences coalesce. After a pause, quiet hours or a runner that was not running, a repeating job runs once and then moves to its next future slot. A late run says when it was due.

## Controls

- **Opt-in runner.** Nothing runs unless you start `run`. It holds an instance lock, so a second runner on the same data folder exits with code 5. It does not register for startup.
- **Pause.** `pause` with no job holds everything. `pause JOB` holds one job. `resume` releases them.
- **Quiet hours.** `quiet 22:00 07:00` defers all jobs inside the window, which may wrap past midnight. A job due during quiet hours runs once after the window ends. `quiet off` clears it.
- **Cancel.** `cancel JOB` ends a job and removes its permission.
- **Stop.** `stop` or Ctrl+C ends the runner within about a second.

After a claim, the runner checks the job state, permission, global pause and stop again before any work, and once more before showing the notice. Each tick claims at most 10 runs. A cancel, pause, revoke or stop that arrives in between is recorded as `cancelled` or `denied`, and no notice appears.

## Notifications

The runner shows a Windows toast by default. A short-lived Windows PowerShell child reads the title and text as JSON on stdin and is killed after 15 seconds. It uses Windows PowerShell's registered application identity, so toasts appear under Windows PowerShell. `--notifier console` prints notices in the runner's terminal instead. Windows focus settings can still hide toasts.

## Storage and logs

Jobs and run history live in ignored `data/automation.sqlite3`. The instance lock is `data/automation.lock`. Run history keeps the latest 1,000 outcomes, as codes and times only. Log events name what happened, such as `automation_run_done` or `automation_grant_revoked`, without job names, messages, queries or paths. At most 100 open jobs are allowed.

## Using automation

```powershell
uv run --locked python -B -m apps.backend.automation add "Stand up" --notify "Stretch and drink water" --every 60
uv run --locked python -B -m apps.backend.automation add "Review" --notify "Weekly review" --at "2026-12-21 09:00"
uv run --locked python -B -m apps.backend.automation add "TODOs" --search "TODO" --daily 17:30 --workspace C:\Users\<you>\Documents\Project
uv run --locked python -B -m apps.backend.automation add "Notes" --notify "Notes changed" --on-change notes.txt --workspace C:\Users\<you>\Documents\Project
uv run --locked python -B -m apps.backend.automation quiet 22:00 07:00
uv run --locked python -B -m apps.backend.automation run
uv run --locked python -B -m apps.backend.automation list
uv run --locked python -B -m apps.backend.automation history
uv run --locked python -B -m apps.backend.automation revoke 3
```

Exit codes: 0 done, 1 store failure, 2 unsupported input, 3 denied as out of scope, 4 declined or changed during review, 5 another runner is active.

## Verification

```powershell
uv run --locked --extra backend --extra browser --extra documents pytest -q -W error
uv run --locked python -B -m scripts.test_automation --toast
```

On 19 December 2026 the acceptance script started separate runner processes and passed 27 checks:

- A runner killed before the due time ran nothing. A second runner was refused while one was active. The restarted runner showed the once job a single time, and a later restart did not repeat it.
- A claim left by a simulated crash was recorded as interrupted and never shown.
- With everything paused, a due job was held. After resume it ran once. A paused job, a cancelled job and a revoked job did not run, and the revoked one was recorded as denied. A job revoked and allowed again ran once. A denied once job could not be allowed again. Resuming the paused job ran it once.
- Quiet hours covering the current time deferred a due job. It ran once after quiet hours were turned off.
- One Windows toast was shown through the PowerShell worker, which reported success.
- No temporary files remained.

Offline tests cover trigger validation, local-day and coalescing arithmetic, quiet windows that wrap midnight, action validation including credential-like text, the read-only search count, a claim that cannot be repeated, a job edited outside review, cancel, pause, global pause, stop and revoke arriving between claim and notice, per-tick budgets, notifier failure, the job limit, file triggers with cooldown, deletion and a removed workspace, the instance lock, stale claims, content-free logs and the CLI.

## Limitations

- **Runner in a terminal.** Jobs run only while `run` is active in a signed-in session. No startup entry, service or scheduled task is created. Distribution and startup options belong to Phase 15.
- **Narrow actions.** Reminders and search counts only. No file changes, desktop control, browser, connector or model calls happen in the background.
- **Toast evidence.** The worker confirmed that Windows accepted each toast. Whether a person saw it was not checked, and Windows focus settings can hide toasts.
- **At most once.** A run cut short by a crash is not retried.
- **Local trust.** Other local programs with access to the data folder can edit the database. A changed job is denied, but a program could also delete jobs or history.
- **File triggers poll.** Watched files are hashed on every tick, every 15 seconds by default, up to the 10 MiB workspace limit.
- **Clock changes.** Times follow the system clock and local time zone. A clock moved backwards delays the next interval, and daylight saving shifts follow Windows rules.

See [ADR 015](../decisions/ADR-015.md).
