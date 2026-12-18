# Phase 14 · Performance and security

**Implementation · 100% complete** for agreed performance budgets measured on the development machine, one shared emergency stop honored by every JARVIS process, and an audit of denial, revocation, recovery, redaction and stop across execution paths.

## Budgets

The operator agreed these budgets for the Core Ultra 5 115U development machine with one display. Each is about 1.5–2 times the worst earlier result. `scripts/bench_budgets.py` measures all of them and exits with an error if any fails or cannot be measured.

| Budget | Limit | Measured 19 Dec 2026 | Result |
|---|---|---|---|
| Shared stop to quiet, worst path | 250 ms | 181 ms | Pass |
| Observation to action p95, concurrent | 1,000 ms | 766 ms | Pass |
| Audio recognition p95, concurrent | 2,000 ms | 1,448 ms | Pass |
| Local Qwen reasoning p95, warm | 2,500 ms | 1,806 ms | Pass |
| Peak working set, JARVIS process tree | 512 MiB | 468 MiB | Pass |
| Ollama model resident | 1.7 GiB | 1,573 MiB | Pass |
| Memory search p95 at 10,000 records | 500 ms | 463 ms | Pass |
| Automation tick p95, 100 jobs | 100 ms | 77 ms | Pass |
| Toast delivery, worst of 3 | 2,000 ms | 500 ms | Pass |
| Idle runner CPU, % of one core | 1 % | below timer resolution | Pass |

How each is measured:

- **Shared stop.** Time from latching a temporary stop flag until each target is quiet. The automation runner process exited in 115 ms, the hotkey listener process exited in 181 ms, and a real local Qwen generation through the private route was cancelled with HTTP 503 in 6 ms.
- **Real-time engine.** Three 20-second runs of `scripts/bench_realtime.py --model`. The table shows the worst run. Every interruption check held in every run, and the engine interrupt took at most 29 ms.
- **Memory.** 10,000 records with random unit vectors, so the full-text index and the vector scan are full size. Each of 20 queries is embedded by the pinned local model. Full-text search alone had a p95 of 8 ms.
- **Automation.** 100 interval jobs. Idle ticks had a p95 of 2 ms. Ticks that claimed and dispatched the 10-run budget had a p95 of 77 ms.
- **Idle runner.** A runner holding 100 jobs that were not due was sampled for 60 seconds after start-up. It used no measurable CPU time at the 15.6 ms resolution of Windows process times.

### Optimizations

| Path | Before | After | Change |
|---|---|---|---|
| Memory search p95, 10,000 records | 983 ms | 463 ms | Vectors shortened from 1,024 to 512 values. Scan reads IDs and vectors only |
| Automation busy tick p95 | 96 ms | 77 ms | One SQLite connection per job store instead of one per transaction |

**Memory vectors.** The operator chose 512-value vectors over adding numpy or raising the budget. Qwen3 embeddings keep their meaning when shortened. The store keeps the first 512 values and renormalizes them. Vectors saved before Phase 14 are shortened in place the next time the store opens, without the model. A vector that is unusable after shortening is removed, and its record stays searchable by text. The Phase 11 evaluation was run again with the change:

| Recall@1 / Recall@3 | 1,024 values (Phase 11) | 512 values |
|---|---|---|
| Semantic only, all 28 | 0.96 / 1.00 | 0.93 / 1.00 |
| Fused (shipped), all 28 | 0.93 / 1.00 | 0.93 / 1.00 |
| Fused, paraphrases 12 | 0.83 / 1.00 | 0.83 / 1.00 |

There were no out-of-scope results. At the 0.45 floor every correct result was kept and one of four unanswerable questions still returned a record, as before. Query embedding and ranking took a median of 210 ms.

**Job store.** Each claim is still committed with full rollback-journal durability before dispatch. Write-ahead logging was tried and was slower on this machine, because each new connection set up shared memory.

## Shared emergency stop

`apps/backend/emergency.py` gives every JARVIS process in the checkout one stop. Latching it creates `data/emergency.stop`. While that entry exists, gates refuse new dispatch, processes refuse to start work, and running processes notice within 50 ms, set their own stop latch and cancel their workers. The stop survives restarts. Only the operator clears it:

```powershell
uv run --locked python -B -m apps.backend.emergency stop
uv run --locked python -B -m apps.backend.emergency status
uv run --locked python -B -m apps.backend.emergency clear
```

`clear` needs an interactive terminal and the word `CLEAR`. Any entry at the path, or a path that cannot be inspected, counts as stopped.

**What latches it.** Ctrl+Alt+F8, the **Decline / STOP** buttons in the agent and browser panels, the desktop assistant's **Emergency stop** button and tray item, and the `stop` command. Closing a panel, pressing Esc, declining a review inside a task and exiting the desktop assistant stay local to that process. A local stop never spreads by itself.

| Process | While latched | When latched during work |
|---|---|---|
| Control, agent and browser panels | Refuse to open | Hotkey listener ends the latch. Gates deny dispatch, including between typed characters |
| Voice panel | Microphone buttons disabled | Mutes the current turn and discards late answers |
| Perception picker and guide | Selection disabled | Revokes the session and ends the worker and overlay |
| Desktop assistant (Rust) | Starts stopped | Watcher stops the turn and closes the worker's stdin |
| Tools CLI and connectors | Exit code 6 | Gate denies, and a running connector server is closed |
| Automation runner | Exit code 6 | Stops claiming, rechecks before each notice and exits with code 6 |
| Memory CLI | Refuses `remember` and `index`. Reads and forgetting still work | Not applicable |
| Private HTTP route | HTTP 503 | Cancels the generation in flight with HTTP 503 |
| Terminal chat | Refuses the question | Cancels the generation in flight |

## Audit across execution paths

Every path was checked for five properties. The table names the tests that cover each.

| Path | Denial | Revocation | Recovery | Redaction | Stop |
|---|---|---|---|---|---|
| Control | `test_reject_invalid_requests`, `test_changed_target_consumes_review` | `test_review_cancel_and_one_use` | `test_interrupted_sequence` | Audit log scan | `test_stop_during_resolution_prevents_dispatch`, `test_hotkey_listener_refuses_to_start_while_latched`, `scripts.test_control` |
| Agent | `test_invalid_goals_have_no_effect`, `test_target_change_after_review_is_refused` | `test_requires_literal_approval_at_every_step` | `test_partial_work_never_replayed` | Audit log scan | `test_interrupt_mid_typing_stops_between_characters`, `scripts.test_emergency` |
| Browser | `test_external_post_denied_without_explicit_approval` | `test_mismatched_request_revokes_session` | `test_cancel_after_review_before_post` | Audit log scan | `test_dispatch_rechecks_expiry_and_stop`, `scripts.test_emergency` |
| Perception | `test_denied_worker_result_consumes_approval` | `test_revoke_before_read`, `test_guide_one_shot_and_revoke` | `test_stop_worker_and_discard_late_result` | Audit log scan | Picker halts on the stop. Not checked by hand |
| Voice | `test_control_text_and_unknown_commands_are_inert` | `test_mute_interrupts_every_stage_and_discards_late_answers` | `test_failure_returns_to_mute` | No transcript files | Panel mutes on the stop. Not checked by hand |
| Real-time engine | `test_dispatch_rechecks_proposal_and_basis_age_and_single_use` | `test_interrupt_cancels_a_pending_gate_review` | `test_interrupt_aborts_a_running_dispatch_and_waits_for_it` | `test_delivery_order_latency_and_private_repr` | Engine interrupt in `bench_budgets` |
| Desktop assistant | `test_invalid_question_never_sent` | Rust `exact_single_use_review` | `test_private_reply_and_cancellation` | Replies stay in the panel | Rust `stop_is_latched_and_expiry_denies`, watcher in `shell.rs` |
| Memory | `test_rejects_invalid_and_credential_like_text` | `test_reads_and_deletes_are_scoped_before_ranking` | `test_vectors_stored_before_phase_14_are_shortened_in_place` | `test_events_carry_no_content` | `test_memory_refuses_writes_but_allows_reads_and_forgetting` |
| Tools and connectors | `test_paths_outside_the_workspace_are_refused`, `test_unapproved_tools_and_declined_calls_reach_nothing` | `test_review_shows_scope_and_binds_to_unchanged_target` | `test_undo_never_overwrites_later_edits` | `test_pdf_worker_does_not_inherit_jarvis_settings` | `test_tools_cli_refuses_and_stops_during_review`, `test_connector_server_is_closed_by_the_shared_stop` |
| Automation | `test_a_job_changed_outside_review_is_denied` | `test_revoked_permission_is_recorded_as_denied_and_can_be_restored` | `test_a_claim_cut_short_is_interrupted_not_repeated` | `test_logs_carry_events_not_content` | `test_automation_runner_refuses_and_stops`, `test_serving_runner_exits_when_another_process_stops` |
| HTTP route and chat | `test_authentication_validation_and_errors` | Client disconnect in `test_cancel_and_busy` | `test_cancel_and_busy` | `test_unexpected_errors_are_redacted` | `test_api_refuses_and_cancels_generation`, `test_chat_stops_an_in_flight_answer` |

`tests/test_security_audit.py` checks the whole backend statically:

- Every log call passes one allowlisted literal event name, or an outcome code from a fixed enum, with no arguments. The formatter never writes message text, arguments or tracebacks.
- No call uses a shell, `eval`, `exec`, `compile`, `__import__`, `os.system`, `os.popen` or `os.startfile`.
- Every module that starts a child process passes a filtered environment or removes the API token first.
- Every entry point and the Rust desktop shell refer to the shared stop.

### Findings fixed

- **PDF worker environment.** The Phase 12 PDF worker inherited the full environment, including `JARVIS_API_TOKEN`. It now gets the environment without any `JARVIS` variables.
- **Computed log events.** Two log calls chose between event names with a conditional expression. Both were safe but escaped review by literal name. They now use separate literal calls.
- **Fixtures and the real stop.** The control and agent acceptance scripts used the checkout's stop flag, so the control fixture's synthetic hotkey latched it for everything else. They now use a private temporary flag.

## Verification

```powershell
uv lock --check
uv pip check
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked --extra backend --extra browser --extra documents pytest -q -W error
uv run --locked --extra backend --extra browser python -B -m scripts.test_emergency
uv run --locked --extra backend python -B -m scripts.bench_budgets
uv run --locked --extra backend python -B -m scripts.eval_memory --semantic
```

On 19 December 2026:

- 390 tests passed and one platform test was skipped. Rust unit tests passed: 3 passed and the opt-in native test was ignored. `cargo fmt --check` and the TypeScript build passed.
- `scripts.test_emergency` passed 18 checks with real processes and a temporary flag. While the stop was latched, the control, agent and browser panels refused to open. The tools CLI, automation runner, a new memory record and a chat question were refused. Clearing without an interactive terminal was refused. A running automation runner stopped in 122 ms and a hotkey listener in 168 ms after another process latched the stop. The stop stayed latched, and work resumed only after clearing.
- `scripts.bench_budgets` met all ten budgets.
- Earlier acceptance scripts still passed: control (including the hotkey latching its private flag), agent, agent with real-time interruption, browser, tools with 9 checks, memory with 14 checks for the fixture and live embedder, and automation with 27 checks.

## Limitations

- **Desktop assistant not run live.** The Rust stop watcher compiled and its unit tests passed. The opt-in native test could not run because a desktop instance started earlier by the operator held the executable. Its test now also checks that the tray stop latches the shared stop.
- **Panels not checked by hand.** The voice panel and perception picker halt on the stop in code. No person has clicked through them while latched.
- **Real keypress.** Ctrl+Alt+F8 was exercised by posting the hotkey message to the listener, not by pressing the keys.
- **One machine.** Budgets apply to the development machine. Phase 15 covers other hardware.
- **Narrow memory headroom.** Memory search is within 40 ms of its budget at 10,000 records. Query embedding takes about 210 ms of that.
- **Shared stop scope.** The stop covers JARVIS processes from this checkout. It cannot recall a generation Ollama already started, an approved connector server's own work, or text and audio already delivered. A desktop build outside the checkout cannot find the flag and starts stopped. Local programs that can write the data folder can clear or latch it.
- **Polling.** Processes check the flag every 50 ms, plus process exit time. A flag deleted while a process is shutting down does not restart it.

See [ADR 016](../decisions/ADR-016.md).
