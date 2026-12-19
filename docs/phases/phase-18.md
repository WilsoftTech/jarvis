# Phase 18 · Interface redesign

**Implementation · 100% complete.** The native panel test passed with the redesigned view. In the real WebView2 on mains power, Performance mode idles at 5.3–5.5 % of one core against 5.1–7.8 % for the Phase 17 panel, within the operator's budget of 5 points over the old panel, and warm Qwen answers stay within 2 % of the still core. All ten Phase 14 budgets were met on mains. Release build not rebuilt. See [Verification](#verification).

Approved by the operator on 19 Dec 2026 from the [proposal](../proposals/interface-redesign.md), with Motion in place of GSAP. Presentation only: no new Tauri command, permission or authority. Reviews, deadlines, voice turns, tasks and the stop stay with the Rust host, as in [Phase 08](phase-08.md), [16](phase-16.md) and [17](phase-17.md).

## What changed

- **Real-time intelligence core.** A Three.js scene replaces the SVG ring: a noise-deformed translucent shell with flowing contour lines, energy filaments, orbital rings and instanced particles. It reacts to real host state through an explicit state machine.
- **Startup sequence.** Energy point, core assembly, the "JARVIS · By Wilsoft Labs" wordmark and the real first answers from the host. Any key or click skips it, and a setting turns it off.
- **Command centre.** Phase 17 task steps show a progress bar, a mark and a word for each status: planned, executing, completed, failed, expired, declined, stopped and awaiting approval.
- **Settings sheet.** Graphics quality, motion and startup. A read-only model line.
- **Design system.** Tokens, four bundled typefaces, glass surfaces, focus rings.

The quick guide, the 700 ms approval arming, every button label and the order of the question box are unchanged, so the native test needs no change.

## Design tokens

Defined once in `apps/desktop/src/styles/tokens.css`.

| Token | Value | Use |
|---|---|---|
| `--bg-0` | #050810 | Page, core canvas |
| `--bg-1` | #0A101C | Upper gradient |
| `--surface` | #111A29 | Buttons; `--glass` is the same at 62 % |
| `--blue` | #00A8FF | Primary action, active core |
| `--cyan` | #22D3EE | Focus ring, listening |
| `--violet` | #8B5CF6 | Thinking and executing accents |
| `--text`, `--text-2`, `--text-3` | #F1F5F9, #94A3B8, #64748B | Text levels |
| `--ok`, `--warn`, `--err` | #34D399, #FBBF24, #F87171 | Signals |

Borders are 14 % or 26 % slate. Radii are 8, 12 and 16 px.

## Typography

| Family | Role | File |
|---|---|---|
| Space Grotesk | Wordmark, headings | `space-grotesk.woff2` |
| Manrope | Interface and conversation text | `manrope.woff2` |
| Geist Mono | Tags, step status, diagnostics, startup checks | `geist-mono.woff2` |
| Orbitron | Core status line and the startup skip hint only | `orbitron.woff2` |

Each is the Latin variable WOFF2 from Fontsource 5.3, covering weights 400–700 and more, under the SIL Open Font License 1.1. The licence sits beside each file in `src/fonts` and is copied to `dist/fonts`. Fonts load from the app itself. The CSP is unchanged.

## Animation responsibilities

| Library | Owns | Never touches |
|---|---|---|
| Three.js | Core geometry, shaders, particles, rings, bloom | DOM |
| Motion | Startup timeline (`useAnimate` sequence), content swaps, settings sheet, toast, step list, progress bar | The canvas |
| CSS | Hover and press feedback, the approval arming bar, the still core's breathing | Anything Motion animates |

Each property has one owner. The startup timeline animates its own elements; its exit fades the content first and the backdrop after (`when: "afterChildren"`), so the two screens never overlap.

## Intelligence core

`src/app/coreState.ts` maps the three host snapshots to one state, in priority order:

| State | When | Look |
|---|---|---|
| Disconnected | The last poll failed | Dim slate, nearly still |
| Error | Emergency stop, unusable data, failed request or failed task step | Red, slow |
| Awaiting approval | A question or task step under review | Amber, restrained pulse |
| Speaking | Microphone stage `speaking` | Cyan, strong pulse |
| Listening | Stages `opening`, `wake`, `listening` | Bright cyan, wider particle spread |
| Thinking | Task planning or a question running | Blue to violet, fast orbits |
| Executing | Task running | Blue and violet |
| Success | Answer received, or every task step completed | Green for 1.6 s, then idle |
| Idle | Otherwise | Slow rotation, gentle breathing |

A lost host is never shown as working or successful. The engine eases colours and motion toward the new state, so transitions never jump.

**Audio reactivity is stage-driven.** By design the WebView has no microphone access and audio stays in the Windows speech child. Listening and speaking animate from the host's stage, not from sound levels. A bounded level signal from the host is a Phase 19 candidate.

## Rendering architecture

- `CoreView.tsx` decides between the engine and the still SVG core. The still core is used with reduced motion, without WebGL, with a software renderer (`webgl.ts`), and after a lost context.
- `engine.ts` is loaded with a dynamic import after first paint, in its own 580 KB chunk. It owns one `WebGLRenderer`, one timer-scheduled frame loop and every GPU resource, and disposes all of them on unmount or quality change. Each engine gets a fresh canvas.
- All motion runs in shaders from one shared set of uniforms. Particle positions are computed on the GPU. Filaments and rings are each one geometry, so a frame is five draw calls.
- **Rest.** In WebView2 on the reference laptop each presented WebGL frame costs about one point of a core, whatever the scene or CSS. So a calm state (idle, awaiting approval, error, disconnected) animates for 2.5 s after it begins, then drops to its rest cap. In Performance the rest cap is 0: the last frame is held and no loop runs until the state changes. Active states always animate.
- Rendering stops while the panel is hidden, while the startup overlay or settings sheet covers it, and when the window is minimized.

## Graphics quality

| Mode | Active | Calm, first 2.5 s | Settled calm | Pixel ratio | Particles | Filaments | Bloom |
|---|---|---|---|---|---|---|---|
| **Performance** (default) | 15 fps | 15 fps | Still frame | 1 | 500 | 4 | No |
| Balanced | 60 fps | 30 fps | 30 fps | ≤ 1.5 | 1,400 | 7 | No |
| Cinematic | 60 fps | 60 fps | 60 fps | ≤ 2 | 3,200 | 10 | Yes, low |

Active states are listening, thinking, speaking, executing and success. If most frames over two seconds take 1.6 × their budget, the view drops one mode for the session and says so in Settings. Preferences live in WebView `localStorage` under `jarvis.view.v1` and hold no user content.

## Components

```
apps/desktop/src/
  main.tsx               mounts App
  app/App.tsx            the assistant: host commands, guards, layout
  app/hooks.ts           host polling (unchanged contract), settings, reduced motion, success settling
  app/coreState.ts       state machine, pure
  app/settings.ts        preferences and render profiles, pure
  app/text.ts            interface copy
  app/types.ts           host snapshot types
  core/CoreView.tsx      engine or fallback, lifecycle
  core/engine.ts         Three.js scene (lazy chunk)
  core/shaders.ts        GLSL
  core/looks.ts          per-state visual parameters
  core/webgl.ts          hardware detection
  core/Fallback.tsx      still core
  ui/Startup.tsx         startup sequence
  ui/TaskCenter.tsx      command centre
  ui/SettingsSheet.tsx   settings dialog
  styles/*.css           tokens, base, core, panels, startup
  fonts/                 WOFF2 files and OFL licences
apps/desktop/tests/      Node test runner, pure logic
scripts/check_view.py    headless Edge acceptance and measurement
```

## Accessibility

- Every control is reachable by keyboard, with a 2 px cyan focus ring on a dark gap.
- The status line is an `aria-live` region with a word for each state. Steps carry a mark and a word. No state depends on colour alone.
- Errors are announced with `role="alert"`. Settings is a modal dialog that takes focus, closes on Esc and returns focus to its button. Esc then dismisses the panel as before.
- Approval buttons keep their 700 ms arming, with a visible arming bar.
- Windows' reduced-motion setting, or the in-app choice, skips startup, shows the still core and removes transitions.

## Dependencies

| Package | Version | Licence | Why |
|---|---|---|---|
| `three` | 0.187.0 | MIT | Real-time core. Runtime. |
| `motion` | 15.0.3 | MIT | Interface animation and the startup timeline. Runtime. Peer range covers React 19.3. |
| `@types/three` | 0.187.0 | MIT | Type checking. Development. |

Motion brings `framer-motion`, `motion-dom` and `motion-utils` (MIT) at runtime. `@types/three` brings six development-only packages, MIT except `@dimforge/rapier3d-compat` (Apache 2.0), none of them bundled. GSAP was not added (operator decision, non-open licence). React Three Fiber was not added: one canvas does not justify a second reconciler. `npm audit` reported no vulnerabilities. Unit tests use Node's built-in runner, with no test framework.

## Verification

On 19 and 20 Dec 2026, on the reference machine:

```powershell
cd apps/desktop
npm ci --ignore-scripts --no-audit --no-fund
npm test
npm run build
cd ../..
uv run --locked --extra browser python -B -m scripts.check_view --out <folder>
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\desktop.ps1 -BuildOnly
cargo test --locked --manifest-path apps/desktop/src-tauri/Cargo.toml -- --ignored --nocapture
uv run --locked --extra browser python -B -m scripts.measure_view --answers 12
uv run --locked --extra backend python -B -m scripts.bench_budgets
```

- `npm test`: 14 passed. The state machine, success settling, settings validation, render profiles including the Performance still frame, and the greeting.
- `tsc` strict with no unused locals: no errors. `npm run build`: passes. `npm audit`: no vulnerabilities.
- `scripts.check_view`: 80 checks passed in headless Edge with the Intel GPU through ANGLE. Every state at 442 × 640 and the 380 × 540 minimum showed the expected label, with no clipping and the stop, Talk and dismiss controls fully visible. Also checked: exact proposal text, approval and step arming, unchanged native test labels, Esc dismissal, keyboard reach and focus ring, the settings dialog and stored quality, quality switching, guide anchors, startup with real and unreachable hosts (which claims nothing it could not check), skipping, Windows and in-app reduced motion, and WebGL disabled.
- Native panel test, run twice with the final engine changes the second time: tray dismissal and restore, a spoken command, a dictated question reviewed and denied, mutes ending turns in 46–70 ms, denial and approval from React, a local Qwen reply, and the emergency stop releasing the voice worker in 52–55 ms. The shared stop was clear afterwards.
- `cargo test`: 15 passed, 1 ignored. Python: 495 passed, 1 skipped. Ruff, `uv lock --check` and `uv pip check` clean.
- Phase 14 budgets on mains power: all 10 met (stop to quiet 75 ms, memory search 445 ms, automation tick 36 ms, Qwen reasoning 2,194 ms). On battery earlier, memory search and the automation tick failed as in Phases 15 and 17.

### Measurements

`scripts/measure_view.py` launches the debug build with a temporary loopback debugging port, set only for that process through WebView2's `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS`, and reads CPU per WebView2 process type. It excludes the Rust host, which is unchanged. The Phase 17 panel was measured the same way from a build of commit `ece58a4`'s view.

Idle, 15 s after a 4 s settle, mains power, display at 150 %:

| View | WebView2 CPU, % of one core | WebGL draws/s |
|---|---|---|
| Phase 17 panel | 5.1, 5.7, 7.8 | 0 |
| Still core (reduced motion) | 4.9, 5.1 | 0 |
| **Performance** | **5.3, 5.5** | 0 |
| Balanced | 19.4, 19.6 | 150 |
| Cinematic | 31.8, 32.6 | 1,140 |

On battery every figure was roughly double: Phase 17 panel 11–12 %, Performance 11.3–16.4 % over eleven runs, Balanced 37–40 %, Cinematic 65–71 %.

Warm local Qwen answers through the panel, Approve click to reply, 12 per side, Performance against the still core:

| Run | Animated median / p95 | Still median / p95 |
|---|---|---|
| Mains 1 | 1,035 / 1,052 ms | 1,025 / 1,035 ms |
| Mains 2 | 1,035 / 1,052 ms | 1,019 / 1,036 ms |
| Battery | 1,542 / 1,753 ms | 1,522 / 1,722 ms |

How the design got there, all in the real WebView2 on battery:

- **The first build measured only the page's main thread in headless Edge** (4.1 %), which hid compositor and GPU work. In WebView2 the same Performance build used 25–30 % in total against 11 % for the old panel.
- Removing the CSS mask, the backdrop blur or the page gradients changed nothing. Halving draw calls by merging filaments and rings changed nothing. Hiding the canvas saved about six points. The cost tracks presented frames.
- At 30 fps while thinking, answers were 11 % slower at the median and 18 % at p95. At 15 fps, pooled over 36 answers, 7 % and 2 %. With the final build, 1–2 %.
- Holding a still frame after a calm state settles brought Performance idle to the old panel's level.
- One early battery run drew at about 26 fps at idle and was not reproduced in 16 later runs. Its cause is unknown.

The entry bundle grew from 235 KB to 422 KB (React and Motion). The 3D engine is a 580 KB chunk loaded after first paint. Fonts add 82 KB.

## Limitations and open checks

- **Performance idle is a still frame.** After 2.5 s in a calm state the core stops moving in Performance mode. Balanced and Cinematic keep moving and cost 14 and 27 points more on mains.
- **Active states cost CPU.** While listening, thinking, speaking or executing, Performance draws 15 frames a second, about 15 points of a core on battery.
- **Release build not rebuilt.** Rebuilding would overwrite the published 1.0.0 output. The debug build was tested.
- **Stage-driven audio.** No sound levels reach the view.
- **Fixed window.** The panel stays 442 × 640 and not resizable. Sidebar, multi-screen workspace and resizing are Phase 19 candidates.
- **Measurement port.** `scripts/measure_view.py` opens a loopback debugging port on the process it starts. It is a development tool and is not used by the shipped application.
- **Out of scope, as proposed.** Screen preview, conversations, memory and history screens, cloud providers, pause, resume and retry.
