# Phase 37 · Voice-started app tasks

**Implementation · 100% complete** in the development build.

## Before you start

Register the apps JARVIS may use from an interactive terminal, for example:

```powershell
uv run --locked --extra backend python -m apps.backend.hands register notepad
uv run --locked --extra backend python -m apps.backend.hands register calculator
```

Nothing is registered by default. Without registered apps, spoken requests stay ordinary questions.

## Using it

With Talk or hands-free, say a request that starts with an action and names a registered app:

- “Open Notepad and type hello”
- “Launch the calculator”
- “In Notepad, type my shopping list”

JARVIS says “Planning that. Approve each step in the panel.” The panel comes to the front, the local model plans the steps, and each step waits for **Approve step** within 30 seconds. **Stop task** or Esc ends it. Hands-free keeps listening for “Hey Jarvis” during the task. The typed editor stays hidden while hands-free is on.

A request only counts as a task when it starts with open, launch, start, run, type, write, enter, press, click, close, “switch to”, “go to” or “in”, **and** names a registered app. “Write me a poem” and “What is Notepad?” are answered as questions.

## Safety

Speech can now start planning, but it still cannot approve anything. A step is approved only by a click in the visible panel, the same as a typed task. Anyone nearby can make the panel open a plan, but no step runs without that click. A request that arrives while a task is running, the assistant is busy or the emergency stop is on is shown but not planned. See [ADR 042](../decisions/ADR-042.md).

## Verification

- With the in-memory Notepad and Calculator presets, the local Qwen3-VL planner turned “Open Notepad and type hello” into a launch step and a typing step in 11.9 seconds. It turned “launch the calculator” into one launch step in 1.6 seconds. Nothing was executed.
- Tests cover the phrase rules, unregistered apps, length limits, an unreadable registry, the `task` event, hands-free forwarding only stages and tasks, keeping legacy dictation on review, and host handling. The host test covers taking a task once, never as a result, closing on a duplicate, and mute discarding an untaken task.
- `scripts/ci.ps1 -Check All` passed: 797 Python tests with the usual documents-extra skip, 16 Node, 26 Rust with the interactive test excluded, and headless Edge at both window sizes. Voice tests now default to an empty registry and never read the checkout's `data/apps.json`.

## Remaining checks

A later local check with registered Notepad routed “open Notepad and type hello” to Qwen and verified the launch and type plan without executing it. End-to-end desktop approval remains untested. Focus-stealing rules may stop Windows from raising the panel over a full-screen app. Physical microphone use is untested and no installer was rebuilt.
