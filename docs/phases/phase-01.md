# Phase 01 · Technology baseline

**Implementation · 100% complete** for the foundation stack.

This is the current foundation policy. The original Phase 01 FastAPI build and [hardening review](phase-01.1.md) remain historical evidence. [ADR 003](../decisions/ADR-003.md) records the transition. The [proposed roadmap](../ROADMAP.md) includes AI provider interfaces in Core foundation. The existing local model runtime and HTTP API stay optional. Their earlier phase labels are historical.

| Technology | Purpose | Phase 01 |
|---|---|---|
| Python 3.12+ | Core engine | Required. Current compatibility range is 3.12 through 3.14 |
| uv | Resolution, locking, environment sync and commands | Required |
| Pydantic | Typed validation | Required |
| pydantic-settings | Environment configuration | Required |
| SQLite via sqlite3 | Local persistence of check metadata | Standard library |
| asyncio | Asynchronous execution of the offline check | Standard library |
| logging | Structured application events | Standard library |
| pytest | Automated tests | Development |
| Ruff | Linting and formatting | Development |
| Git | Version control | Required |
| FastAPI | Local backend API | Optional backend, outside the required foundation |
| React + TypeScript | Desktop UI | Deferred to Phase 08 |
| Tauri 2 | Native desktop application | Deferred to Phase 08 |
| Ollama | Local model inference | Optional external runtime |

python-dotenv is a direct runtime dependency for strict, non-interpolating parsing. It already belongs to the pydantic-settings dependency graph. SQLite, logging and asyncio need no PyPI packages.

Run `uv run --locked python -m apps.backend.core`. Successful validation replaces a single SQLite row with the public version and UTC timestamp. Errors fail the check. This is operational metadata only. No conversational memory or agent tasks are stored. See [setup and verification](../../README.md) and [the roadmap](../ROADMAP.md).
