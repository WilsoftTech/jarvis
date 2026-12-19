# Proposal · Interface redesign of the desktop assistant

**Status · Phase 18 approved on 19 Dec 2026 with the scope below, using Motion instead of GSAP, Performance as the default quality and the written brief (no images were supplied). Complete; see the [Phase 18 guide](../phases/phase-18.md). The operator set the idle budget at 5 % on 19 Dec 2026.** The workspace phase outlined below is not approved, will take a later number (Phase 19 became local Whisper dictation) and needs its own explicit approval, as [AGENT.md](../../AGENT.md) requires.

## Problem

The operator supplied a redesign brief: a cinematic, premium interface for the [desktop assistant](../phases/phase-08.md) with a real-time Three.js intelligence core, a startup sequence, a multi-screen workspace, a computer-use command centre, model management and a design system built on four bundled typefaces. The brief requires that every security boundary is kept, that nothing is faked and that controls exist only where the backend supports them.

## Audit of the current assistant

| Area | Today |
|---|---|
| Window | One Tauri 2 window, 442 × 640, fixed size, always on top, no decorations ([tauri.conf.json](../../apps/desktop/src-tauri/tauri.conf.json)). It already is the floating assistant. |
| View | One React 19 file, [main.tsx](../../apps/desktop/src/main.tsx) (215 lines), and 63 lines of CSS. An SVG ring is the only visual. No router, no state library, no animation library. |
| State | The view polls three host snapshots every 200 ms: question review (`snapshot`), microphone turn (`voice`) and app-control task (`task`). The Rust host owns every review, deadline and stop. React only displays them. |
| Commands | `propose`, `decide`, `clear`, `act`, `step`, `end_task`, `listen`, `mute`, `speak_replies`, `dismiss`, `drag`, `stop`. Nothing else is reachable from the view. |
| Build | TypeScript 7 check and esbuild. Three runtime dependencies: React, React DOM and the Tauri API. `main.js` is 235 KB. |
| CSP | `default-src 'self'`, IPC only. Local fonts and WebGL fit. No remote fonts or CDNs. |
| Baseline, 19 Dec 2026 | `pytest` 495 passed and 1 skipped, Ruff clean, `uv lock --check` and `uv pip check` clean, `cargo test` 15 passed and 1 ignored, `npm run build` passes. |

## What the brief asks against what exists

| Brief item | Status | Why |
|---|---|---|
| Design tokens, four typefaces, glass surfaces, focus states, reduced motion | **Can build** | Presentation only. All four families are SIL Open Font License 1.1 and can be bundled as WOFF2 with their licences. |
| Three.js core with states idle, thinking, executing, awaiting approval, success, error, disconnected | **Can build** | Each state maps to an existing host snapshot. *Disconnected* is the existing IPC failure path. |
| Listening and speaking states | **Can build, stage-driven** | The host reports the microphone stage. |
| Audio-reactive geometry | **Needs host work** | By design the WebView has no microphone permission and audio is handled only by the Windows speech child ([security](../security.md#voice-in-the-desktop-assistant)). True reactivity needs the voice worker to report a bounded level value through the host. Until then the core animates by stage, and the guide says so. |
| Startup sequence that shows real service states, skippable | **Can build** | Uses the first snapshots. No artificial waits. |
| Computer-use command centre: plan, steps, statuses, approval, cancel, emergency stop | **Can build** | Restyles the existing Phase 17 task view. |
| Pause, resume and retry | **Not supported** | The host has no pause. Security forbids automatic retry. A manual retry would be a new host command. |
| Live desktop or screenshot preview | **Conflicts** | The panel has no capture permission ([ADR 010](../decisions/ADR-010.md)). Capture is a separate, per-read approval in the Phase 02 picker. |
| Conversations screen | **Conflicts** | No transcript database is created, by design ([security](../security.md#desktop-assistant)). |
| Task history and memory management | **Needs host work** | Memory is opt-in and CLI-driven. The panel has no read path to it. |
| Model management for OpenAI, Claude, Gemini | **Not supported** | The only provider is local Ollama with Qwen3 1.7B. The brief forbids presenting unsupported providers as working. A read-only "Local · Qwen3 1.7B · status" indicator can be built. |
| Multi-screen workspace with collapsible sidebar, resizable, ultrawide and 4K | **Needs host work** | Needs a resizable main window or a second window, plus a decision on always-on-top. |
| Floating compact mode, always-on-top toggle | **Partly** | The panel already floats. A toggle is a small host change. |
| Microphone, capture and floating-window permission switches | **Partly** | Microphone is already per-turn by click. Capture does not exist in the panel. |

## Proposed split

Two phases, as with Phases 16 and 17, so the presentation work can ship without widening authority.

### Phase 18 · Interface redesign (presentation only)

No new Tauri commands, no new authority, no change to reviews, deadlines or the stop.

1. **Design system.** Tokens from the brief (colours, spacing, radii, elevation), the four typefaces bundled as WOFF2 under `src/fonts` with their OFL texts, a shared `tokens.css`.
2. **Component split.** `main.tsx` becomes `app/`, `core/`, `screens/` and `ui/` modules. One `coreState()` function derives the core state from the three host snapshots, so the state machine is explicit and unit-testable.
3. **Intelligence core.** Plain Three.js, not React Three Fiber: one canvas, one owned render loop, explicit disposal, no extra reconciler. Shader-deformed translucent sphere, filaments, instanced particles, orbital rings, selective bloom in *Cinematic* only. Lazy-loaded after first paint. Paused when the window is hidden. Frame cap of 30 or 60 by quality mode. Static SVG fallback when WebGL is unavailable or reduced motion is on.
4. **Quality modes.** Performance, Balanced and Cinematic, stored in `localStorage`. Default **Performance** on the reference machine, because Qwen runs on the same laptop.
5. **Startup.** Fade, energy point, core assembly, wordmark "JARVIS · By Wilsoft Labs", real first-snapshot state, then the panel. Skippable with a key and a stored setting. Never longer than the first snapshot plus the entrance animation.
6. **Screens within the existing window.** Home (core, greeting, input, mic, status, local model indicator), Task (the command centre for Phase 17 steps), Settings (quality, startup, reduced motion, speak replies). The quick guide is kept.
7. **Accessibility.** Keyboard order, visible focus, `aria-live` status, labels on every control, text and icons beside every colour, stop and approval reachable by keyboard, unchanged 700 ms approval arming.

Out of scope for Phase 18: screenshot preview, conversations, memory and history screens, cloud providers, pause, resume and retry, window resizing.

### Phase 19 · Workspace host extensions (separate approval, later)

Candidates, each a host change with its own review: a resizable workspace window with a sidebar, an always-on-top toggle, a bounded microphone level for audio reactivity, a read-only model status, a read-only task history from the opt-in memory store. Not designed in detail here.

## Dependencies

| Package | Version | Licence | Use | Recommendation |
|---|---|---|---|---|
| `three` + `@types/three` | 0.187.0 | MIT | Core renderer | Add. No alternative gives shader deformation and particles. |
| `motion` (Framer Motion) | 15.0.3 | MIT | View transitions, dialogs, micro-interactions | Add. Peer range covers React 19.3. |
| `gsap` | 3.15.1 | GSAP Standard "no-charge" licence, **not open source** | Startup timeline | **Decide.** The licence is free but proprietary and carries use restrictions. The same timeline can be built with Motion's `animate()` sequences, avoiding a third animation library and a non-OSI licence. |
| `@react-three/fiber` | 9.8.2 | MIT | — | Do not add. One canvas does not justify a second reconciler. |

Fonts are downloaded once from the upstream projects and committed with their licences. No CDN at runtime.

Expected bundle growth is about 700–900 KB minified, mostly Three.js, loaded after first paint.

## Performance

The reference machine is a Core Ultra 5 115U laptop with integrated graphics and 15.6 GiB RAM, which also runs Qwen. Phase 18 must:

- keep all Phase 14 and Phase 15 budgets, re-run on mains power;
- measure panel CPU, GPU and working set at idle and while a Qwen answer runs, before and after, per quality mode;
- proposed new budgets for agreement: idle panel CPU under 3 % of one core in Performance, rendering stopped when the panel is hidden, no regression above 10 % in the warm Qwen answer p95.

## Acceptance

- Offline tests for the state derivation (every host snapshot maps to exactly one core state, disconnected never shows success), for quality settings and for reduced-motion fallback.
- Existing Python, Rust and native panel checks pass unchanged. The native panel test still approves, denies, steps through a task and stops.
- `tsc` strict, `npm run build`, release build of the installer.
- Screenshots of every state and screen at the window size, checked for clipping.
- WebGL disabled and reduced motion each show the static fallback.
- Budgets above measured and recorded.

## Decisions for the operator

1. Approve **Phase 18** with the scope above, or widen it now to include the Phase 19 host changes.
2. **GSAP:** add it under its no-charge licence, or build the startup timeline with Motion.
3. Approve downloading and committing the four OFL font families, and installing `three`, `@types/three` and `motion` from npm.
4. Default quality on the reference machine: Performance (recommended) or Balanced.
5. The brief mentions design inspiration images. None reached this session. Provide them, or proceed from the written brief.
