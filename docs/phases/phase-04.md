# Phase 04 · Visual intelligence

**Implementation · 100% complete** for read-only control localization.

## Locate a control

Run `uv run --locked python -m apps.backend.perception` on an interactive Windows desktop. Choose **Select in 5s**, switch to a safe window and let the picker identify it. Review its identity, choose **Locate once (pixels + controls)** within 30 seconds and switch back within five seconds. Keep the window active and stationary. Use **Cancel / clear** to revoke the read or clear results.

The picker reports unique roles with width, height and top-left position in physical desktop pixels. Negative positions are possible. Repeated roles, overlapping candidates, disabled controls and weak outlines are omitted. An empty list means the locator abstained. A read failure can indicate a changed layout, unavailable render, exhausted traversal budget or timeout.

## Verification

```powershell
uv run --locked --extra backend pytest -q -W error
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\test_perception.ps1
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\test_perception.ps1 -DpiAware
```

The last two commands open a disposable foreground form. Run separately with permission. Each checks physical position and size against an independent Win32 rectangle, rejects duplicate buttons, rejects stale preview geometry and verifies the existing preview. Only the fixture is eligible for capture.

| Fixture mode | Verified physical button dimensions |
|---|---|
| DPI virtualized | 192 × 48, 240 × 60, 288 × 72, 384 × 96 |
| Per-monitor DPI aware | 128 × 32, 160 × 40, 192 × 48, 256 × 64 |

The tests used one physical display and varied fixture sizes. Physical mixed-DPI monitor transitions and other applications remain unverified. The [locator](../decisions/ADR-006.md) cannot read labels, perform OCR, interpret arbitrary scenes or trigger actions. No independent audit is implied.
