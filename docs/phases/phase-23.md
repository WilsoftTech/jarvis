# Phase 23 - Runtime performance

**Implementation 100% complete** for the real-time stream adapters, local
semantic search and scheduler queries. Release approval remains separate.

## Measured scope

The Phase 22 run missed four latency limits. We kept the Phase 14 thresholds,
three 20-second concurrent runs, two audio producers, local Qwen model,
10,000 synthetic records and 20 memory queries. The real-time workload changed
from repeated one-shot process launches to sustained streams. Each concurrent
run includes worker startup. Sequential baseline measurements still launch
one-shot workers. The old and new concurrent numbers describe different worker
lifetimes. Neither measures end-to-end Talk latency or proves faster microphone
dictation.

Each audio producer synthesizes and recognizes a fresh command, then waits
until its observation leaves the queue. This bounds outstanding work without
changing the drop policy for live push sources. Display geometry is sampled on
demand at up to 10 Hz. Interrupting either stream reaps the worker. See
[ADR 025](../decisions/ADR-025.md).

Large semantic searches use the optional memory extra. NumPy filters batches
of 512 scoped vectors and scalar scoring decides every retained result.
The fallback uses the same scalar scoring for every row. Existing databases,
embedding dimensions and similarity thresholds are unchanged.

## Windows results on mains power

Run from a prepared environment with the local models available.

```powershell
uv run --locked --extra backend --extra memory python -B -m scripts.bench_budgets
uv run --locked --extra backend --extra memory python -B -m scripts.eval_memory --semantic
uv run --locked --extra backend python -B -m scripts.test_voice
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/ci.ps1
```

| Budget | Earlier pass | Final run | Limit |
|---|---:|---:|---:|
| Shared stop to quiet | 84.5 ms | 93.6 ms | 250 ms |
| Observation to action p95 | 144.7 ms | 141.9 ms | 1,000 ms |
| Concurrent audio p95 | 798.6 ms | 717.3 ms | 2,000 ms |
| Warm reasoning p95 including input age | 1,195.1 ms | 1,096.8 ms | 2,500 ms |
| Peak process tree | 452.4 MiB | 451.0 MiB | 512 MiB |
| Resident model | 1,573 MiB | 1,573 MiB | 1,740.8 MiB |
| Memory search p95 | 293.2 ms | 292.8 ms | 500 ms |
| Automation tick p95 | 37.4 ms | 57.7 ms | 100 ms |
| Toast delivery | 1,129.4 ms | 1,321.5 ms | 2,000 ms |
| Idle runner CPU | 0.0% | 0.0% | 1% |

Both runs passed all ten budgets. Engine interruption checks held across
all three trials in each run. The worst interrupt took 66.1 ms in the earlier
run and 72.5 ms in the final run. A separate 20-second run delivered 76 audio
samples, dropped none to overflow and discarded two at interruption.
No child processes or later actions remained. One-shot generated wake,
command, rendering and cancellation checks passed.

Between these passes, a repeat after explicitly closing stream input passed all four original
latency targets. Its automation tick reached 105.1 ms against 100 ms.
The scheduler now skips future jobs in SQL before decoding job arguments.
It keeps file triggers without timestamps eligible and prunes run history
by the first expired ID. The per-tick limit, separate durable claim and
completion transactions, permission checks and emergency stop are unchanged.

## Correctness checks

The new geometry reader matched the one-shot reader on two successive
samples. Two requests to one speech worker recognized the expected generated
command. In the 28-query local embedding evaluation, semantic and fused
retrieval both scored 0.93 recall at one and 1.00 at three. There were zero
out-of-scope results. A separate 1,035-vector test compared the accelerated
and scalar scans at the threshold, immediately above it and across a partial
final batch.

Local CI passed dependency checks, lint, formatting, desktop build and headless
Edge. Python passed 585 tests with one dependency-absence test skipped.
Desktop passed 14 tests and Rust passed 20 with the optional native panel
test ignored. The Phase 22 operator voice check was not repeated.

## Limits of verification

Power was online at the start and end. Battery operation, physical microphone
replacement, a rebuilt installer and independent release review remain open.
The optional accelerator was installed for the performance run. The scalar
fallback has correctness coverage and no new performance claim.
