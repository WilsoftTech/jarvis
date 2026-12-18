# Phase 10 · Real-time multimodal engine

**Implementation · 100% complete** for bounded coordination of concurrent screen, audio, reasoning and action streams, with live measurement on one machine.

## Engine

`apps/backend/realtime/engine.py` coordinates streams on one asyncio loop. It uses only the standard library.

- **Observations.** Each screen, audio or reasoning item has a source, epoch, sequence number, monotonic capture time and a payload hidden from its representation. Each source has a bounded queue. When full, the oldest item is dropped. Items older than the source age limit are discarded when published and again when consumed. `latest()` takes the newest fresh item and marks older ones as superseded.
- **Derived results.** A reasoning result keeps the capture time and epoch of the input it answers. A slow answer to an old utterance is dropped instead of acting on outdated context.
- **Actions.** A proposal must be based on a fresh observation from the current epoch. One proposal can be pending at a time. Dispatch claims it once and rechecks the epoch, the proposal's own age and the observation's age before running the blocking call in a worker thread. A started dispatch cannot be recalled.
- **Interruption.** `interrupt()` advances the epoch, clears every queue and pending proposal, and runs registered cancel hooks such as `ApprovalGate.cancel`. It cancels every tracked worker and waits up to five seconds for cleanup. Anything published later with the old epoch is discarded.
- **Workers.** At most eight tracked tasks by default. `sources.py` wraps the existing perception worker so cancellation kills its child process, and recognizes synthesized speech with the existing command grammar.

| Source | Queue capacity | Maximum age |
|---|---|---|
| Screen | 2 | 1.5 s |
| Audio | 4 | 3 s |
| Reasoning | 2 | 10 s, measured from the audio it answers |
| Action | 1 pending | 2 s |

The engine has no UI, model access or permissions of its own. It is not yet connected to the desktop assistant, voice panel or control gate. Voice still has no route to actions.

## Benchmark

```powershell
uv run --locked python -B -m scripts.bench_realtime --seconds 20
uv run --locked --extra backend python -B -m scripts.bench_realtime --seconds 30 --model
uv run --locked --extra backend python -B -m scripts.bench_realtime --seconds 30 --model --reasoning-age 1.5
```

The benchmark uses no microphone, window capture or Windows control. The screen stream repeatedly reads display geometry through the perception worker. Two audio loops recognize synthesized "what time is it" in memory. Reasoning answers with the fixed command reply or, with `--model`, the approved local Qwen3 model. An in-memory recorder stands in for action dispatch and never reaches the control gate.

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

Each PowerShell worker starts a new process, so CPU use is dominated by startup. Observed CPU time across the tree was 70–90 seconds per run. That figure is approximate because short-lived children can finish between samples.

## Verification

```powershell
uv run --locked --extra backend --extra browser pytest -q -W error
```

Offline tests use a fake clock and fake workers. They cover delivery order and latency, drop-oldest overflow, stale discard at publish and delivery, waiting consumers, and interruption of workers, queues, proposals and gate reviews. They also cover the grace-period failure, proposal single use, withdrawal and expiry, worker limits, input validation, killing the perception worker on cancel, the fixture speech threshold, and reading Windows counters for this process.

## Limitations

The screen stream reads display geometry only. Continuous window capture would need visible, revocable consent under the security invariants and is not added. Physical microphone input, live control dispatch and integration with the desktop and voice panels remain future work. Results are from one run per configuration on one machine. Phase 14 sets formal budgets. See [ADR 012](../decisions/ADR-012.md).
