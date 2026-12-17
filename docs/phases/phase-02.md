# Local text and reasoning · Earlier Phase 02

This guide preserves the existing implementation and benchmark record. In the [proposed 15-phase plan](../ROADMAP.md), provider interfaces belong to Core foundation (01) and Computer perception is Phase 02. The existing API phase value follows the earlier numbering.

Implementation verified on the development machine, pending independent review. No voice, computer actions, durable memory or cloud fallback. [ADR 002](../decisions/ADR-002.md) records the design.

## Use

Install the optional Python backend with `uv sync --locked --inexact --extra backend`. With Ollama running, run `uv run --locked --extra backend python -B -m apps.backend.chat` from the project root. Use `/think What is 17 plus 25?` for slower reasoning. The terminal ignores previous turns and Ctrl+C closes the active stream and exits. No HTTP token is needed for this direct local client.

## Optional HTTP session

The public metadata listener works without a model. GET /api/v1/status reports phase 2. Health only indicates process liveness. The default server deliberately returns 404 on POST /api/v1/ask. To enable the private route on a separate unused loopback port, use a dedicated Windows PowerShell window at the project root. The example assumes the default IPv4 host. Keep this shell private. Confirm the new server started in its own window before sending any request. Never send the token to an unverified listener.

```powershell
$sessionToken = & .\.venv\Scripts\python.exe -B -c "import secrets; print(secrets.token_hex(32))"
if ($LASTEXITCODE) { throw 'Token generation failed' }
try {
    $env:JARVIS_API_TOKEN = $sessionToken
    $env:APP_PORT = '8766'
    $env:APP_HOST = '127.0.0.1'
    Start-Process powershell.exe -WorkingDirectory $PWD.Path -ArgumentList '-NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\dev.ps1'
} finally {
    $env:JARVIS_API_TOKEN = $null
    $env:APP_PORT = $null
    $env:APP_HOST = $null
}
```

In the original session after confirming readiness, use a synthetic prompt.

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8766/api/v1/ask -Headers @{Authorization="Bearer $sessionToken"} -ContentType 'application/json' -Body '{"prompt":"What is 17 plus 25?","reasoning":true}' -TimeoutSec 100 -MaximumRedirection 0
```

Stop the new server with Ctrl+C and clear the variable with `Remove-Variable sessionToken`. Use a fresh token every session. The server accepts a 64-character lowercase hexadecimal token in its process environment only. Never put it in .env. See [trust limits](../security.md).

The JSON body allows only a nonblank prompt of at most 1,024 UTF-8 bytes and an optional boolean reasoning flag. Body limit 8 KiB, upload timeout 5 seconds, generation deadline 90 seconds. Context 2,048 tokens, output budget 256 or 768 with reasoning. Responses contain answer and truncated. A missing final answer fails closed. Internal thinking fields are discarded. HTTP 401 means invalid authorization, 408 upload timeout, 413 oversized request, 415 unsupported media type, 422 invalid input, 429 busy, 503 unavailable or invalid model response, and 504 inference timeout. Disconnecting cancels the provider task. One active request per server process.

## Benchmark and evidence

Windows 11 x64, Intel Core Ultra 5 115U, Python 3.14.11, Ollama 0.40.23. User-approved Qwen3 1.7B Q4_K_M, 1,359,293,444 bytes in Ollama's catalog. The runtime reported about 1,573 MiB for the loaded model. This does not measure peak system RAM. Run `.\.venv\Scripts\python.exe -B -m scripts.benchmark` for the synthetic workload. Results depend on cache and concurrent load.

| Probe | Observed result |
|---|---|
| First answer with model initially unloaded | 2.542 s to first answer token, 2.652 s total |
| Three warm arithmetic prompts | 0.273–0.383 s to first answer token, 2/3 exact |
| Water cycle, 88 generated tokens | 5.101 s and 5.940 s in two runs, 17.25 and 14.81 tokens/s including overhead |
| Addition 17 + 25 | Fast mode repeatedly returned 32. Reasoning mode returned 42 in 5.992 s on the final benchmark |
| Real authenticated loopback test | Missing authorization 401, overlapping generation 429, client disconnect cancelled provider in 3 ms in the final run. Follow-up reasoning and classification returned HTTP 200 with 42 and Yes. |
| Terminal smoke test | Correctly identified Nairobi as Kenya's capital |

The cancellation measurement is client disconnect to Python task cancellation, not guaranteed engine shutdown. All inference calls used loopback. No network isolation of the separate Ollama process was imposed. These examples do not establish general accuracy. Check consequential answers independently.

Before the [uv migration](../decisions/ADR-003.md), the 54-case offline suite passed on the verified interpreter. pip check and the 25-pin verifier passed. Tests cover missing and mismatched models, redirects, incomplete generation, authentication, concurrency, cancellation, response filtering and all earlier HTTP contracts with the phase field updated. The Phase 01.1 follow-up fixes drop failed log writes, reject percent references with punctuation and reject unknown lock groups. Only README.md was included in the first Git commit. Further implementation requires explicit approval under the current roadmap.
