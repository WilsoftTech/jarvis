# Phase 02 · Computer perception

**Implementation · 100% complete** for the one-window picker. Physical multi-display verification remains open.

This is the second phase of the [15-phase roadmap](../ROADMAP.md). The [earlier Phase 02](phase-02.md) records local text inference. Neither the old API phase field nor the inference benchmark measures perception readiness.

## Try it

Use an interactive Windows desktop with the project's Python environment, Tkinter, Windows PowerShell 5.1 and the Windows UI Automation assemblies. No model, API server, administrator privileges or additional packages are required.

```powershell
.\.venv\Scripts\python.exe -B -m apps.backend.perception
```

1. The picker lists display origins, physical pixel dimensions and the primary display. Launching it does not read window contents.
2. Click **Select in 5s**. Switch to a harmless test window and keep it active until selection finishes. The timer precedes worker startup. Allow a few additional seconds for Windows.
3. Return to the picker and verify the process, PID, window handle, bounds and intersecting display numbers. No title or control text is requested. Select again if uncertain.
4. Choose **Inspect controls once**, **Preview pixels once** or the [Phase 04 visual read](phase-04.md). Immediately switch back to the same window and leave it active and stationary. Return to the picker to see the result. A retry requires a fresh selection.
5. **Cancel / clear**, Esc while the picker has focus, or closing the picker revokes the selection, cancels pending work and clears the local view. The selection and result each expire after 30 seconds. Approval close to expiry can time out during the second countdown.

## Scope

- Controls show role, optional native child class, enabled state and position. Inspect at most 128 UI Automation control-view descendants. Skip password nodes, offscreen entries, controls outside the window and other process IDs. Some applications expose few or no usable controls.
- Preview requests one whole window, bounded to 8,192 pixels per axis and 16,777,216 total pixels. The local view is downscaled to at most 720 × 400. No screen-wide capture, file export, clipboard transfer, continuous observation, OCR or computer input.
- Each worker has a ten-second deadline. A changed target, absent foreground window, timeout, access failure or revoked selection produces no preview. A failed render never triggers a whole-screen fallback.
- Approval applies to a window, not a specific document or tab. Changes inside the same window remain possible. Use a nonsensitive fixture. Operating-system and application rendering behavior can vary. See [security](../security.md) and [ADR 004](../decisions/ADR-004.md).

## Verification procedure

Windows 11 on one 1920 × 1200 display passed the interactive fixture checks below. UI Automation exposed a generic pane for the synthetic button. The separate Win32 class check identified Button. A hidden picker check exercised synthetic preview rendering, clearing, cancellation and actual display-worker termination. Multi-display coordinate handling passed simulated tests. Physical multi-display and mixed-DPI behavior remain unverified.

Run `uv run --locked pytest tests/test_perception.py -q` for synthetic checks. These never inspect the desktop. They cover negative monitor coordinates, a spanning window, edge contact, missing and expired approval, single-use scope, timeout, revocation before and during a read, and discarded results.

The following optional interactive check opens a temporary synthetic Windows form and obtains a one-window preview. Run it only with permission, let the fixture retain focus and wait for automatic closure. The test binds reads to the fixture handle. It checks the foreground identity, native button classification, omission of button text, rejection of altered bounds and an expected color in the returned PNG. It does not write an image.

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\test_perception.ps1
```

For physical multi-display acceptance, repeat the picker workflow with a synthetic window on each display and spanning a boundary. Check negative origins and mixed scaling, move the window after selection to verify rejection, then cancel a preview before delivery. Record the Windows build, display layout and results without retaining screenshots.
