# Phase 03 · Computer control

**Implementation · 100% complete** within the practice pad boundary.

Implemented for the bundled Windows practice application. Verification below is implementation evidence. Independent security review remains open.

## Run

Use an interactive standard-user Windows session with Python, Tk and uv as described in the [README](../../README.md).

```powershell
uv run --locked python -m apps.backend.control
```

1. Review **Launch practice pad** and confirm within 30 seconds. A separate disposable editor opens. Return to the panel for each subsequent action.
2. Keep the checkbox visible and release mouse buttons for pointer movement. Click toggles the checkbox via a native button message. It works independently of the pointer.
3. Enter 1–64 printable ASCII characters for typing. Leave no selection. Use synthetic text only. Text is visible in the confirmation and pad. Scrolling moves the editor three lines. Maximize and restore affect the pad window. Manually restore minimized windows first.
4. Decline to discard a proposal. Press **Ctrl+Alt+F8** anywhere on the interactive desktop or click **STOP** in the panel to latch cancellation. Restart the panel for a new session. Close the old pad separately to discard edits. A new session cannot adopt an existing pad.

## Limits and recovery

The controller disables operation if the hotkey cannot register. It dispatches one action at a time with a six-second cooperative deadline, a four-second launch readiness poll and 150 ms native message timeouts. Typing checks authorization between characters. Native calls already in flight can finish after cancellation. No rollback or automatic action retry occurs. Inspect any partial effects before another approval.

Checks observe process and controls, cursor position, checkbox state, editor length, first visible line or window state. Editor length cannot prove exact content. A scroll near the boundary may move fewer than three lines and report an unverified result. The caret can change between checks. No arbitrary applications, model input, API route, global typing, clipboard or persistence are involved.

## Verification

```powershell
uv run --locked --extra backend pytest -q -W error
uv run --locked python -B -m scripts.test_control
# Optional, also moves the real pointer once to the checkbox
uv run --locked python -B -m scripts.test_control --move-pointer
```

The offline tests use fake targets and clocks. The separate interactive script approves its own fixed synthetic operations and closes its own fixture. The Windows run exercised launch, one real pointer move, checkbox, typing, scrolling both ways, maximize and restore. Rechecks rejected stale geometry and a foreign session. A synthetic WM_HOTKEY delivered to the registered listener interrupted typing after one character and prevented new actions. A panel smoke check exercised declined launch, conflicting hotkey registration and the STOP button. Physical shortcut keystrokes and multi-display cursor behavior remain unverified.

See [ADR 005](../decisions/ADR-005.md) and [security limits](../security.md).
