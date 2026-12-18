# Phase 06 · Browser intelligence

**Implementation · 100% complete** for the isolated practice form workflow.

## Run on Windows

Use an interactive standard-user session with the project Python environment, Tk and an existing Microsoft Edge installation. Close the Phase 03 and 05 panels before starting. Each needs exclusive registration of Ctrl+Alt+F8.

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\setup.ps1 -Browser
.\.venv\Scripts\python.exe -B -m apps.backend.browser
```

1. Enter a synthetic note of 1–48 ASCII letters, digits, spaces, periods, underscores or hyphens. Avoid secrets. Choose **Review workflow**.
2. Approve opening an isolated headless Edge session, then approve filling the field. The review window is the visible interface.
3. Check the exact note and receipt destination. Approve the POST once or decline to stop. The terminal reports success only after checking the local receipt.
4. Press Ctrl+Alt+F8 to stop, or decline during review. Esc and window close also cancel a pending review. Actions already in progress may finish. Start a fresh session to retry.

The three reviews expire after at most 30 seconds each within a 90-second workflow. Edge launch has a 12-second timeout. Page operations use four-second timeouts. These limits are cooperative and browser cleanup can take additional time.

## Verification

```powershell
.\.venv\Scripts\python.exe -B scripts/check_lock.py --browser
.\.venv\Scripts\python.exe -B -m pytest -q tests/test_browser.py
.\.venv\Scripts\python.exe -B -m scripts.test_browser
```

The final command opens disposable headless Edge processes and approves synthetic fixtures only. It verified an exact GET and POST, confirmed a declined submission generated no POST and intercepted a meta-refresh redirect to an unauthorized origin. An interactive smoke check exercised the three review buttons with synthetic input. Unit tests cover expiry, cancellation, replay, changed data, wrong origins, methods and order.

## Scope

Both HTTPS origins use reserved `.invalid` names and in-memory responses. No HTTP listener, live account, remote submission or arbitrary web browsing is supported. A failed launch may indicate missing Edge or local policy. Do not weaken browser protections. See [ADR 008](../decisions/ADR-008.md).
