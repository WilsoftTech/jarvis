# Phase 01.1 · Foundation hardening and review

**Historical Phase 01.1 snapshot.** All phase references below use the earlier numbering. See the [15-phase proposal](../ROADMAP.md) for current planning. The follow-up review found a logging fallback leak, a percent-expression validation gap and unchecked extra dependency groups. The user subsequently authorized Phase 02. See [Phase 02](phase-02.md) for follow-up verification. The original 31-file manifest below is obsolete for the current tree and must not be used to stage Phase 02.

## Scope and evidence

The initial tree contained 22 untracked project files and no commits. The original synthetic reproduction returned an interpolated marker in status, accepted a malformed environment declaration and a bare port, collapsed distinct server errors, and emitted arbitrary application text. The example comparison passed even with a missing input file. The original setup installed the pins without checking their relationship to the project.

The API still reports version 0.1.0 and phase 1. Review [the architecture](../architecture.md), [security boundaries](../security.md), [roadmap](../ROADMAP.md) and [original scope](phase-01.md).

| Finding | Status | Remediation or remaining work |
|---|---|---|
| JARVIS-M01 | RESOLVED | Disable eager dotenv expansion, reject references, project frozen public metadata, verify synthetic marker isolation |
| JARVIS-M02 | RESOLVED | Reject malformed, valueless, unknown, duplicate and invalid file declarations before binding, including shadowed errors |
| JARVIS-M03 | RESOLVED | Distinguish server readiness, stopping, stopped, bind and startup failures, request failures and unknown events |
| JARVIS-M04 | RESOLVED | Use disposable nondefault files and isolated overrides, check defaults, absence, validation and startup |
| JARVIS-L01 | PARTIALLY RESOLVED | Baseline contents reviewed below. Staging and the first commit require separate approval |
| JARVIS-L02 | PARTIALLY RESOLVED | Active lock graph and declaration checks implemented. Wheel hash verification deferred for the reasons in architecture.md |
| JARVIS-L03 | RESOLVED | Restrict formatter output and test arbitrary messages, exception bodies and extra fields |
| JARVIS-L04 | RESOLVED | AGENTS.md and CLAUDE.md delegate to AGENT.md |
| JARVIS-I01 | RESOLVED | Canonical checks use pip and pytest. No migration to uv or Ruff and no CLI requirement |
| JARVIS-I02 | RESOLVED | Roadmap identifies future components and separates them from today's HTTP service |
| JARVIS-I03 | RESOLVED | Explicit untracked-file inspection, UTF-8 and whitespace checks plus LF policy |

## Verification and Claude Code review

The following commands document the former pip workflow. For current verification use [uv and Ruff](../architecture.md#refreshing-the-lock). If Git is absent from PATH, use the installed Git for Windows command directory in this shell only.

```powershell
$env:Path = "$env:ProgramFiles\Git\cmd;$env:Path"
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider -W error
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -B scripts/check_lock.py
git diff --check
git status --short --branch
git ls-files
git ls-files --cached --others --exclude-standard
git check-ignore .env .env.production dev.env .venv/Scripts/python.exe scripts/__pycache__/file.pyc local.db local.db-wal runtime/test.sqlite logs/session.log test.log.1 models/test.gguf private.key test.pem id_ed25519 .idea/workspace.xml .vscode/settings.json .pytest_cache/nodeids
```

Independently check all candidate files even on an unborn branch.

```powershell
$files = git ls-files --cached --others --exclude-standard
$utf8 = [Text.UTF8Encoding]::new($false, $true)
foreach ($file in $files) {
    $s = $utf8.GetString([IO.File]::ReadAllBytes((Resolve-Path $file).Path))
    if ($s -match '\r|[ \t]+(?=\n)|\n\n\z' -or $s -notmatch '\n\z') { throw "Check whitespace in $file" }
}
```

On Windows with Python 3.14.11 the implementation run passed 38 cases, pip check and all 25 active pins. Setup installed into a separate temporary project and preserved a synthetic file on a second run. The developer .env was excluded. Python 3.12 and 3.13 were unavailable and 3.15 is outside the declared range.

The server test supplies the launcher's application and options to a real Uvicorn Server with port zero. It checks 24 concurrent GET /health responses and GET /api/v1/status for exact HTTP 200 contracts, POST /health for 405 and GET /docs, GET /openapi.json and POST /api/v1/run for 404. It checks marker absence, startup, shutdown and closed listeners. Separate cases occupy a port, fail lifespan startup and verify the distinction. No stress, vulnerability database or cross-version certification is implied.

Claude Code should read AGENT.md first, compare the complete tree with this manifest, trace file and process overrides independently, challenge the formatter with new synthetic markers and verify masked invalid settings cannot start Uvicorn. Review lock drift checks, the six original direct dependencies plus two promoted imports, and the phase boundaries. Repeat setup only in a disposable copy without the real .env. Report discrepancies and a separate verdict. Do not edit, stage, commit or start Phase 02 during review.

## Proposed initial commit after explicit approval only

This allowlist doubles as the reviewed 31-file manifest. Review any changed contents and any additional paths before proceeding. Stop if the staged check or manual review fails. No push is intended.

```powershell
$baseline = @(
    '.env.example', '.gitattributes', '.gitignore', 'AGENT.md', 'AGENTS.md',
    'CLAUDE.md', 'DESIGN.md', 'README.md', 'pyproject.toml', 'requirements.lock',
    'apps/backend/__init__.py', 'apps/backend/main.py',
    'apps/backend/api/__init__.py', 'apps/backend/api/health.py',
    'apps/backend/core/__init__.py', 'apps/backend/core/config.py', 'apps/backend/core/logging.py',
    'docs/ROADMAP.md', 'docs/architecture.md', 'docs/security.md', 'docs/decisions/ADR-001.md',
    'docs/phases/phase-01.md', 'docs/phases/phase-01.1.md',
    'scripts/setup.ps1', 'scripts/dev.ps1', 'scripts/check_lock.py',
    'tests/conftest.py', 'tests/test_config.py', 'tests/test_health.py', 'tests/test_lock.py',
    'tests/test_server.py'
)
git add -- $baseline
if ($LASTEXITCODE) { throw 'Staging failed' }
git diff --cached --check
if ($LASTEXITCODE) { throw 'Staged checks failed' }
git diff --cached --stat
git diff --cached
```

Only after confirming the staged diff matches the approved baseline, run the local commit separately.

```powershell
git commit -m "Establish JARVIS Phase 01 foundation and Phase 01.1 hardening"
git status --short --branch
```
