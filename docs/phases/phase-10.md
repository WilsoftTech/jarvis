# Phase 10 · Real-time multimodal engine

**Implementation · 100% complete** for bounded coordination of concurrent screen, audio, reasoning and action streams, live measurement on one machine and interruptible dispatch in the supervised agent.

## Engine

`apps/backend/realtime/engine.py` coordinates streams on one asyncio loop. It uses only the standard library.

- **Observations.** Each screen, audio or reasoning item has a source, epoch, sequence number, monotonic capture time and a payload hidden from its representation. Each source has a bounded queue. When full, the oldest item is dropped. Items older than the source age limit are discarded when published and again when consumed. `latest()` takes the newest fresh item and marks older ones as superseded.
- **Derived results.** A reasoning result keeps the capture time and epoch of the input it answers. A slow answer to an old utterance is dropped instead of acting on outdated context.
- **Actions.** A proposal must be based on a fresh observation from the current epoch. One proposal can be pending at a time. Dispatch claims it once and rechecks the epoch, the proposal's own age and the observation's age. It then runs the blocking call in a worker thread with its own abort event.
- **Interruption.** `interrupt()` advances the epoch, clears every queue and pending proposal, and sets the abort event of any running dispatch. It then runs registered cancel hooks such as `ApprovalGate.cancel` and cancels every tracked worker. It waits up to five seconds for workers and dispatches to stop. Anything published later with the old epoch is discarded. Interruption is not the emergency stop and leaves no lock behind.
- **Workers.** At most eight tracked tasks by default. `sources.py` wraps the existing perception worker so cancellation kills its child process, and recognizes synthesized speech with the existing command grammar.

| Source | Queue capacity | Maximum age |
|---|---|---|
| Screen | 2 | 1.5 s |
| Audio | 4 | 3 s |
| Reasoning | 2 | 10 s, measured from the audio it answers |
| Action | 1 pending | 2 s |

`coordinator.py` runs one engine on a private event-loop thread, so threaded callers such as Tk panels can observe, propose, dispatch and interrupt safely. The engine has no UI, model access or permissions of its own.

## Supervised agent integration

The [Phase 05 agent](phase-05.md) panel creates one coordinator. After you approve a step, the task resolves the pad target again because the review may be up to 30 seconds old. It refuses the step if anything changed, then publishes the fresh observation and dispatches through the engine. The gate receives the engine's abort event through a new optional `abort` argument to `approve_once`. Existing callers are unchanged.

**Interrupt step** or Esc in the panel ends the current task with the outcome `task_interrupted`. During a review it releases the pending review. During typing it stops before the next character. Characters already delivered stay in the editor and are never replayed. The emergency stop is not latched. Inspect and close the pad, then start a new task from the same panel. **Decline / STOP** and Ctrl+Alt+F8 still latch the stop for the whole session.

## Benchmark

```powershell
uv run --locked python -B -m scripts.bench_realtime --seconds 20
uv run --locked --extra backend python -B -m scripts.bench_realtime --seconds 30 --model
uv run --locked --extra backend python -B -m scripts.bench_realtime --seconds 30 --model --reasoning-age 1.5
```

The benchmark uses no microphone, window capture or Windows control. The screen stream repeatedly reads display geometry through the perception worker. Two audio loops recognize synthesized "what time is it" in memory. Reasoning answers with the fixed command reply or, with `--model`, the approved local Qwen3 model. An in-memory recorder stands in for action dispatch and never reaches the control gate.

`--runs N` repeats the run up to ten times and prints the median, minimum and maximum of key measures. It also reports whether every interruption check held in every run.

After the load period it leaves one proposal pending and interrupts while workers and, with `--model`, a generation are active. It then tries the held proposal and a late result from the old epoch. Resource sampling every 100 ms covers this Python process and its descendant processes. Ollama runs separately, so its model memory comes from its own status endpoint.

### Results

Measured on the Core Ultra 5 115U development machine with one display, on 18 December 2026. Latency is from capture to consumption. Audio and reasoning latency include recognition time.

| Measure | No model, 20 s | Model, 30 s | Model, 1.5 s reasoning limit |
|---|---|---|---|
| Alone: screen / audio / reasoning mean | 663 / 815 / 0.1 ms | 508 / 756 / 4,995 ms (load) | 732 / 959 / 1,306 ms |
| Concurrent screen p50 / p95 | 164 / 384 ms | 311 / 831 ms | 571 / 802 ms |
| Concurrent audio p50 / p95 | 804 / 1,114 ms | 1,323 / 1,746 ms | 1,342 / 1,726 ms |
| Concurrent reasoning p50 / p95 | 804 / 1,114 ms | 1,650 / 2,218 ms | 1,450 / 1,488 ms |
| Observation-to-action p50 / p95 | 179 / 386 ms | 292 / 836 ms | 576 / 805 ms |
| Stale answers discarded | 0 of 49 | 0 of 49 | 41 of 49 |
| Screen layouts dropped (full or superseded) | 1 | 0 | 19 |
| Peak working set, this process tree | 428 MiB | 399 MiB | 393 MiB |
| Ollama model resident size | — | 1,573 MiB | 1,573 MiB |
| Peak child processes | 10 | 8 | 8 |
| Interrupt to quiet | 36 ms | 57 ms | 25 ms |
| Generation in flight at interrupt | — | Yes | Yes |
| Children after interrupt | 0 | 0 | 0 |
| Held proposal cancelled by interrupt | Yes | Yes | Yes |
| Late result from old epoch dropped | Yes | Yes | Yes |
| Actions after interrupt | 0 | 0 | 0 |

Repeated runs, 20 seconds each with the model:

| Measure, median (min–max) of 3 runs | 10 s reasoning limit | 1.5 s reasoning limit |
|---|---|---|
| Audio p50 / p95 | 1,183 / 1,498 ms | 1,236 / 1,460 ms |
| Reasoning p50 / p95 | 1,520 / 1,829 ms | 1,439 / 1,474 ms |
| Observation-to-action p50 / p95 | 388 / 629 ms | 490 / 919 ms |
| Stale answers discarded | 0 (0–0) of 37 | 22 (15–25) of 33 |
| Peak working set | 383 MiB (368–403) | 397 MiB (389–409) |
| Interrupt to quiet | 16 ms (9–26) | 28 ms (16–35) |
| All interruption checks held | Yes, every run | Yes, every run |

Each PowerShell worker starts a new process, so CPU use is dominated by startup. Observed CPU time across the tree was 70–90 seconds per run. That figure is approximate because short-lived children can finish between samples.

## Verification

```powershell
uv run --locked --extra backend --extra browser pytest -q -W error
.\.venv\Scripts\python.exe -B -m scripts.test_agent_realtime
```

The second command is an opt-in Windows fixture on disposable practice pads. It needs no foreground focus. It approves only a fixed synthetic plan and interrupts after four characters reach the editor. In the recorded run the task ended as interrupted 2.4 ms after the call. The editor had gained exactly four of 28 characters and the stop was not latched. A second task on a fresh pad then completed launch, typing and checkbox steps through the same coordinator. The existing `scripts.test_control` and `scripts.test_agent` fixtures still passed after the gate change. A startup smoke check opened the agent panel with its coordinator. In a manual panel check, the operator interrupted during the first review. The task ended as interrupted 59 ms later, with nothing launched and no stop latch. Interrupting typing by hand in the panel has not been checked. The live fixture above covers that path.

Offline tests use a fake clock and fake workers. They cover delivery order and latency, drop-oldest overflow, stale discard at publish and delivery, waiting consumers, and interruption of workers, queues, proposals and gate reviews. They also cover aborting a running dispatch, cross-thread coordinator use, the gate abort without stop latching, and coordinated agent tasks: completion, interruption during review and typing, and a target that changes after approval. Further cases are the grace-period failure, proposal single use, withdrawal and expiry, worker limits, input validation, killing the perception worker on cancel, the fixture speech threshold, and reading Windows counters for this process.

## Limitations

- **Deliberately not added.** Continuous window observation was deferred by decision. The screen stream reads display geometry, and the agent observes only its own pad. Voice still has no route to actions ([ADR 009](../decisions/ADR-009.md)). The desktop assistant and voice panel do not use the engine.
- **Inherent.** Interruption stops work between effects. It cannot undo a character, click or scroll already delivered.
- **Measurement scope.** The benchmark's action sink is an in-memory recorder. The real gate path is verified separately by the agent fixture. All measurements come from one machine. Phase 14 sets formal budgets, and Phase 15 covers other hardware.

See [ADR 012](../decisions/ADR-012.md).
