# Engineering rules for JARVIS

Read this file before any change in every phase. Wilsoft Labs is building a local-first Windows assistant for natural conversation and authorized computer interaction. The human controls its scope.

## Before coding

- Inspect the working tree, relevant code, DESIGN.md, decisions and docs/ROADMAP.md. Work only in the explicitly approved phase. Stop at its acceptance gate. Do not scaffold later capabilities or simulate successful integrations.
- Preserve local edits, configuration and existing behavior. Check callers before changing contracts. Obtain approval for breaking changes and document migration and recovery.
- Prefer the standard library. Justify each direct dependency against a current requirement, check maintenance, license, interpreter and wheel compatibility, and separate runtime from development in pyproject.toml. Resolve in an isolated environment, review the uv.lock diff and run uv pip check. No global installs, paid services or speculative packages.

## Implementation and trust

- Codex and Claude Code share these rules. Use the proposed 15-phase sequence in docs/ROADMAP.md for planning. Distinguish previous milestone numbers from current acceptance evidence. Follow the trust boundaries and invariants in docs/security.md. Record verification evidence separately from independent approval.
- Use uv with pyproject.toml and uv.lock. Run uv lock --check, uv pip check, Ruff lint and format checks and pytest. Use --extra backend for the complete suite. Keep FastAPI and Ollama out of the required foundation. See docs/phases/phase-01.md for the canonical stack. Keep security tests synthetic and isolated from the developer's .env.
- For apps/desktop, pin npm packages exactly and run npm test, npm run build and scripts.check_view, and measure rendering changes in the real WebView2 with scripts.measure_view. Follow the tokens, type roles and animation ownership in docs/phases/phase-18.md. The view displays host state and never fakes it.

- Use typed Python, small functions, explicit contracts and centralized validated settings. Keep routing separate from policy and adapters. Use structured event logs and safe public errors. Avoid machine paths and hidden side effects on import.
- Keep services on loopback with least privilege. Never store plaintext credentials or log secrets, user content or sensitive paths. Use OS-protected storage when credentials become necessary. No telemetry by default.
- Treat model output and external content as untrusted. Enforce typed allowlists and scoped filesystem access outside the model. No arbitrary shells or automatic elevation. Future autonomous work needs cancellation, time and step budgets, emergency stop and redacted audit events.
- Require explicit human approval before sensitive actions including destructive edits, privilege changes, accessing private data, external transmission, publishing, downloads or installs outside authorized setup. Explain scope, effects and recovery first. Never assume silence grants consent.

## Verification and handoff

- The user has authorized local Git commits for every completed phase and every completed implementation, including fixes and documentation updates. After verification, stage only the relevant changes, review the staged diff, and commit with a descriptive message. The final implementation commit can also mark phase completion. Do not create empty commits.
- Preserve unrelated changes and staged work. Exclude secrets, local data, environments and downloaded models. Verify the resulting commit and working tree, then report the short commit ID. Read-only reviews remain read-only. Pushing, publishing and starting the next phase require separate explicit authorization.
- Add offline tests for normal behavior, validation, failure and privacy boundaries. Run the suite, relevant scripts and live contract checks. Check Git status and exclusions. Never invent outputs or mark skipped checks as passed.
- Update README, design, roadmap and affected examples with behavior. Record significant decisions, alternatives and consequences in docs/decisions.
- Mark each completed implementation **100% complete** in the roadmap and its phase guide. State the tested scope and any remaining verification gaps separately.
- Finish only when the agreed acceptance checks pass. Report changes, dependency reasons, actual commands and results, limitations and outstanding risk. For a blocker report the failed step, sanitized evidence, attempts, remaining impact and minimum action needed. Continue independent safe work. Wait for explicit approval before advancing.
