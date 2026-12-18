# Phase 05 · Autonomous agent

**Implementation · 100% complete** for supervised multistep practice tasks.

## Run

```powershell
uv run --locked python -m apps.backend.agent --dry-run
uv run --locked python -m apps.backend.agent
```

The first command prints a five-step sample without opening a window or requesting control. The second requires interactive Windows and the same Tk environment as Phase 03. Close the control panel first. Both applications reserve Ctrl+Alt+F8 and fail closed if registration fails.

1. Enter 1–64 printable ASCII characters of synthetic text. Choose whether to toggle the checkbox and scroll down and back up. **Dry run** previews this plan without opening a pad.
2. **Start supervised task** freezes the goal. Review the fresh launch, text insertion and each optional action separately. Return to the agent if the pad takes focus. Avoid interacting with the pad during execution.
3. **Interrupt step** or Esc ends the current task without locking the agent. A review is released, and typing stops before the next character. Inspect and close the pad, then start a new task. See [Phase 10](phase-10.md).
4. **Decline / STOP**, Ctrl+Alt+F8 or closing the panel stops further work for the session. Inspect the pad for partial changes and close it separately to discard them. Restart the agent for another task.

## Execution limits and evidence

A task has at most five steps and 90 seconds including review time. Each review lasts at most 30 seconds. Each dispatch has a six-second cooperative limit. Native calls in flight can finish later. The agent counts a step only after the adapter verifies the result. Verification checks the child controls, editor length change per character, checkbox state and visible line displacement. Editor length cannot prove exact text.

```powershell
uv run --locked --extra backend pytest -q -W error
.\.venv\Scripts\python.exe -B -m scripts.test_agent
```

The second command is an opt-in Windows test. It approves only the fixed synthetic plan and closes its own child. The fixture completed five steps after deliberately losing the first character's verification read. It counted character deliveries, verified final editor length and checked the checkbox. No action was repeated. A separate panel check exercised dry run and cancellation without dispatch. Offline tests cover invalid inputs, review expiry, task deadlines, step limits, partial work, stale targets, concurrent reuse and audit privacy.

This milestone uses a deterministic planner and human authorization. General application control, model-generated plans, durable recovery and unattended operation remain outside scope. No external or irreversible real-world action was attempted. See [ADR 007](../decisions/ADR-007.md).
