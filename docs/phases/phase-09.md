# Phase 09 · Visual overlays

**Implementation · 100% complete** for native Win32 control guidance on one display and the desktop panel tour.

## Guide a window

Run `uv run --locked python -m apps.backend.perception` on an interactive Windows desktop. Choose **Select in 5s**, switch to a safe window and let the picker identify it. Choose **Guide once (pixels + controls)** within 30 seconds and switch back within five seconds.

The picker performs the Phase 04 combined read, then highlights up to four unique native Win32 controls in top-to-bottom order. A cyan outline, a caption and a drawn JARVIS pointer mark the current control. The pointer is painted in the overlay and is separate from the Windows cursor, which stays under your control.

- **Ctrl+Alt+F9** advances to the next control. **Ctrl+Alt+F10** ends the guide.
- The guide ends after 30 seconds, after the last step, or when the target loses focus, moves a control outside its window, or disables or hides a control.
- **Cancel / clear**, Esc in the picker or closing the picker ends the overlay process immediately.
- Clicks and pointer movement pass through the overlay to the window underneath. The overlay never takes focus or keyboard input and has no taskbar entry.

The guide abstains when the locator abstains. Repeated roles, overlapping candidates, weak outlines, non-native controls and controls whose class or bounds change before display are refused. The guide gives no permission to act and has no route to the control gate.

## Desktop assistant quick guide

The Phase 08 assistant has a **Guide** button in its header while idle. It walks through four panel features, moving, review, emergency stop and dismissal, with an in-panel highlight and pointer. **Back**, **Next**, **Done**, **End guide** and Esc dismiss it. Any change of turn state closes it. It sends nothing and does not change the review flow.

## Verification

```powershell
uv run --locked --extra backend --extra browser pytest -q -W error
npm.cmd run build --prefix apps/desktop
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\test_perception.ps1 -Guide
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\test_perception.ps1 -Guide -DpiAware
```

Run the last two commands yourself from an interactive terminal that has focus. They open a disposable foreground form with a native button and edit field, then briefly register Ctrl+Alt+F9 and Ctrl+Alt+F10. A background process cannot take the foreground, so they fail at `select` when launched from an agent or IDE task.

The fixture checks that the overlay has non-activating, layered, click-through and tool-window styles. It reads the overlay's own rendering and compares the highlight pixel with an independent physical Win32 rectangle. It confirms that the window under the highlight is still the target control. It resizes the button during the guide and checks that the highlight follows. It then sends the advance and end messages and expects a clean exit.

Offline tests cover one-shot guide scheduling, revocation that cancels the overlay, abstention without an overlay, removal of extra metadata, duplicate handle rejection and physical coordinates at 100–200% scale.

### Status

| Check | Result |
|---|---|
| pytest, Ruff lint and format, uv lock and pip checks | Passed |
| Desktop TypeScript check and bundle, Rust format and unit tests | Passed |
| Live guide fixture, DPI virtualized and per-monitor aware | Passed in an interactive terminal. Three alignment checks, advance and dismissal in each mode. |

Only one physical display is available. Alignment across multiple displays and live DPI changes between monitors remain unverified. UWP, WPF, browser and other windowless controls have no native child handle and are not guided. See [ADR 011](../decisions/ADR-011.md).
