# JARVIS engineering roadmap

**25 phases · 25 implementations complete**

Completion tracks implementation within the documented scope. Hardware coverage and independent review are recorded separately.

| Phase | Implementation | Verification scope |
|---|---|---|
| [01 · Core foundation](phases/phase-01.md) | 100% complete | Local foundation and optional provider contracts |
| [02 · Computer perception](phases/phase-02-perception.md) | 100% complete | One physical display and simulated layouts. Physical multi-display acceptance remains open. |
| [03 · Computer control](phases/phase-03.md) | 100% complete | Bundled practice pad only. Emergency message tested synthetically. |
| [04 · Visual intelligence](phases/phase-04.md) | 100% complete | Local control localization and ambiguity rejection on synthetic Windows forms |
| [05 · Autonomous agent](phases/phase-05.md) | 100% complete | Supervised practice tasks, bounded execution and read-only recovery after an injected verification failure |
| [06 · Browser intelligence](phases/phase-06.md) | 100% complete | Isolated Edge form, intercepted cross-origin POST, declined submission and unauthorized redirect denial. Live websites remain disabled. |
| [07 · Voice intelligence](phases/phase-07.md) | 100% complete | Single-turn wake, commands, reviewed local dictation, mute and interruption. Recognition tested with generated audio. Physical microphone testing remains open. |
| [08 · Desktop application](phases/phase-08.md) | 100% complete | Tauri floating assistant, tray handlers, approval and denial, local Qwen response, stop and exit. Development build only. |
| [09 · Visual overlays](phases/phase-09.md) | 100% complete | Click-through native control highlights with a drawn pointer, live resize tracking, hotkey advance and dismissal at both DPI modes, and the panel tour. One display only. Multi-display alignment remains open. |
| [10 · Real-time multimodal engine](phases/phase-10.md) | 100% complete | Bounded freshness queues and epoch interruption. Live concurrent display reads, synthesized speech recognition and local Qwen with latency and resource measurements. Stale answers discarded, an in-flight generation cancelled and a pending action blocked, held across repeated runs. Supervised agent dispatches through the engine, and interruption stopped live typing between characters without latching the stop. Continuous window observation and voice actions deliberately excluded. |
| [11 · Memory system](phases/phase-11.md) | 100% complete | Opt-in preferences and task history retrieved after a process restart, owner and scope isolation, and removal of full-text and vector entries with their source, including from the raw file. Full-text and semantic retrieval with the approved local embedding model evaluated on synthetic queries, raising paraphrase recall at rank one from 0.17 to 0.83. Panel task history not checked by hand. |
| [12 · Professional tools](phases/phase-12.md) | 100% complete | Reversible Excel, Word, PDF, code and file tasks on fixtures, read-only Git, and denial of out-of-scope paths, unapproved or stale edits and unapproved connector transfers to a fixture MCP server. Edited Office fixtures opened in Microsoft Excel and Word. Operator driven only. No live third-party connector tested. |
| [13 · Proactive automation](phases/phase-13.md) | 100% complete | Approved reminders and read-only workspace checks on once, interval, daily and file-change triggers. Separate runner processes ran a once job exactly once across a restart and refused a second runner. A crash-interrupted claim was not repeated. Global and per-job pause, quiet hours, cancellation and revoked permission held jobs, and one real Windows toast was accepted. Runs only while the terminal runner is active. Toast visibility not checked by a person. |
| [14 · Performance and security](phases/phase-14.md) | 100% complete | All ten agreed budgets met on the development machine, after shortening memory vectors and reusing job store connections. One shared emergency stop latched across processes and restarts: real panels, CLIs and the runner refused to start, running processes stopped within 250 ms, and work resumed only after clearing. Denial, revocation, recovery, redaction and stop audited across every path, with a static audit test. Desktop assistant stop not run live. Voice and picker halts not checked by hand. |
| [15 · Production release](phases/phase-15.md) | 100% complete | Signed per-user installer, integrity check, versioned data with backups and guarded restore. Clean install, upgrade, rollback, newer-data refusal and both uninstall choices passed 40 of 40 checks in a fresh offline Windows Sandbox. All six agreed release budgets and the Phase 14 budgets met on mains power on the reference machine, not reliably on battery. Test-signed only. |
| [16 · Voice in the assistant](phases/phase-16.md) | 100% complete | One operator-started turn in the Tauri panel with generated audio: a spoken command answered locally, a dictated question placed for review and denied, and mute, Esc and the emergency stop releasing the worker within 55 ms once the device was open. Phase 14 budgets met. Physical microphone and speakers, and the release build, not checked. |
| [17 · Approved application control](phases/phase-17.md) | 100% complete | Registered Notepad and Calculator driven step by step in real windows, each step approved and rechecked: typing verified per character, a calculation read back, a Qwen plan with one step declined, injected document text approving nothing, and the shared stop, worker cancellation and a real Ctrl+Alt+F8 press ending typing within 84 ms. Office limited to navigation in code. Panel stop button not clicked by hand. Release build not rebuilt. Phase 14 budgets checked on battery only. |
| [18 · Interface redesign](phases/phase-18.md) | 100% complete | Real-time Three.js core driven by host state, startup sequence, command centre, settings and design system, presentation only. 80 view checks in headless Edge with a stub host at both window sizes, including reduced motion, no WebGL and an unreachable host. Native panel test passed. In the real WebView2 on mains, Performance idles at 5.3–5.5 % of one core against 5.1–7.8 % for the Phase 17 panel, and warm Qwen answers stay within 2 % of the still core. Phase 14 budgets met on mains. Release build not rebuilt. |
| [19 · Local Whisper dictation](phases/phase-19.md) | 100% complete | Dictated questions transcribed offline by a pinned whisper.cpp model from an in-memory microphone read. Generated speech transcribed exactly, the real microphone opened and closed, and the panel shows the microphone off while transcribing. The operator's own voice in the panel remains to be confirmed. |
| [20 · Release integration](phases/phase-20.md) | 100% complete | Test-signed 1.1.0 passed 60/60 offline Windows Sandbox checks including the desktop, synthetic Whisper speech, app denial, upgrade, rollback and uninstall. A separate standard-user desktop verified signed dialog launch and close using the same program manifest. Physical speech and independent approval remain open. |
| [21 · Windows continuous integration](phases/phase-21.md) | 100% complete | Local Python, desktop, Rust and headless Edge checks passed. The unsigned NSIS installer passed an offline Windows Sandbox smoke test. Workflow lint passed. The first GitHub-hosted run and required-check settings remain unverified. |
| [22 · Voice and runtime reliability](phases/phase-22.md) | 100% complete | Operator confirmed real dictation in the updated panel. Cancellation and simulated device recovery passed. Runtime acceptance, physical device replacement and battery coverage are tracked separately in the phase guide. |
| [23 · Runtime performance](phases/phase-23.md) | 100% complete | All ten budgets passed on mains with sustained geometry and synthetic command streams and optional NumPy search. Battery, physical device replacement and independent release checks remain open. |
| [24 · Windows candidate verification](phases/phase-24.md) | 100% complete | All ten runtime budgets and six package budgets passed on battery. The local test-signed 1.1.1 candidate passed 62/62 offline Sandbox checks including upgrade and rollback with 1.1.0. Physical microphone replacement and independent approval remain open. |
| [25 · Windows release review](phases/phase-25.md) | 100% complete | Compare the 1.1.1 candidate and 1.1.0 rollback files to the recorded checksums and verify each Sandbox check. Independent approval, production signing and physical microphone replacement remain open. |
| [26 · Windows signing workflow](phases/phase-26.md) | 100% complete | Offline argument checks, isolated output and simulated signing through Tauri and NSIS. Live signing, timestamp verification on a clean host and independent review remain open. |
| [27 · Windows packaging callbacks](phases/phase-27.md) | 100% complete | Verified all eight offline callback routes. Production builds require each expected NSIS file. Live signing and clean Windows validation remain open. |
| [28 · Offline payload verification](phases/phase-28.md) | 100% complete | Verified 6,198 staged files from a separate checkout environment across two test releases. Clean Windows installation checks and independent approval remain open. |

## Proposals

[Voice and application control in the desktop assistant](proposals/voice-and-app-control.md) proposed Phases 16 and 17. Both were approved by the operator and are complete.

[Interface redesign of the desktop assistant](proposals/interface-redesign.md) proposed Phase 18, a presentation-only redesign, which the operator approved with Motion instead of GSAP. It also outlines workspace host extensions, which are not approved and will take a later phase number. Phase 19 became local Whisper dictation, approved on 20 Dec 2026 ([ADR 021](decisions/ADR-021.md)). Any next phase needs explicit operator approval.

## Engineering objectives

| Phase | Engineering objective | Planned work | Acceptance check |
|---|---|---|---|
| 01 | Core foundation | Project architecture, configuration, AI provider interfaces and automated testing. | Install the [foundation stack](phases/phase-01.md) in a clean environment. Verify strict settings, logging, SQLite check metadata and provider error handling. |
| 02 | Computer perception | Detect displays, active windows and accessible UI elements. Capture a single approved window in the [local picker](phases/phase-02-perception.md). | Identify the active window and its controls across displays, exclude unrelated content and stop capture on revocation. |
| 03 | Computer control | Route mouse movement, clicks, keyboard input, scrolling, window management and application launches through centralized authorization. | Exercise each control in a test app, deny an unauthorized target and interrupt an action with the emergency stop. |
| 04 | Visual intelligence | Interpret screen content and identify interactive elements using pixels and accessibility data. | Locate controls across display scales and abstain when a target is ambiguous. |
| 05 | Autonomous agent | Plan tasks, validate and execute actions, verify results and recover from failures. | Complete a multistep fixture, prove dry runs have no side effects, enforce time and step limits and recover without repeating an irreversible action. |
| 06 | Browser intelligence | Navigate websites, interact with forms and complete browser workflows in an isolated profile. | Complete a local form workflow, block an unauthorized redirect and require approval before external submission. |
| 07 | Voice intelligence | Add speech recognition, spoken responses, wake-word activation, mute and interruption. | Complete a spoken exchange offline. Verify mute prevents activation and interruption stops speech. |
| 08 | Desktop application | Build a native Windows interface, system tray and floating assistant using Tauri 2, React and TypeScript. | Open and dismiss the assistant, approve and deny a request, trigger emergency stop and exit from the tray. |
| 09 | Visual overlays | Add screen annotations, highlights, step-by-step guidance and a distinct agent cursor. | Keep highlights aligned across displays and scaling changes. Allow dismissal while preserving user pointer control. |
| 10 | Real-time multimodal engine | Coordinate concurrent screen, audio, reasoning and action streams with bounded queues and cancellation. | Measure latency and resource use under simultaneous input. Discard stale observations and stop pending actions after interruption. |
| 11 | Memory system | Store opt-in preferences and task history. Support semantic retrieval, provenance and deletion. | Retrieve approved facts after restart, enforce access scope and remove derived index entries with their sources. |
| 12 | Professional tools | Integrate Excel, Word, PDFs, coding workflows, scoped file operations and external services through approved connectors including MCP. | Complete reversible tasks on fixture files and deny out-of-scope access, unapproved edits and unauthorized transfers. |
| 13 | Proactive automation | Support scheduled tasks, workflow triggers, notifications and opt-in background operations. | Run a scheduled job once across restart. Respect pause, quiet hours, cancellation and revoked permissions. |
| 14 | Performance and security | Optimize latency and resource use, audit permission enforcement and improve reliability. | Compare measurements with agreed budgets. Test denial, revocation, recovery, redaction and emergency stop across execution paths. |
| 15 | Production release | Deliver a signed Windows installer, evaluation benchmarks, deployment guidance, upgrades and rollback. | Run release benchmarks on supported hardware and verify clean install, upgrade, rollback and uninstall on a fresh Windows system. |
| 16 | Voice in the assistant | Open the microphone for one turn from the desktop assistant. Answer fixed commands locally and place dictated questions in the reviewed question box. Optionally speak replies. | Complete a turn with generated audio in the real panel. Prove transcripts never skip review, and that mute, dismissal and emergency stop release the device. Keep the Phase 14 budgets. |
| 17 | Approved application control | Register applications at a terminal. Turn a request into a checked plan of typed steps and approve each one in the panel, against a fresh, rechecked target. Keep Office documents on the Phase 12 tools. | Drive Notepad and Calculator in real windows, decline a step from a Qwen plan, show injected text approves nothing, and stop typing within 250 ms. Keep the Phase 14 budgets and Phase 15 data rollback. |
| 18 | Interface redesign | Design system, bundled typefaces, a real-time Three.js core driven by host state, a startup sequence, a command centre and settings. No new host commands. | Show every host state correctly at both window sizes, never show success while disconnected, keep approvals, stop and labels unchanged, fall back without WebGL or with reduced motion, and measure the cost per quality mode. |
| 19 | Local Whisper dictation | Replace Windows dictation for spoken questions with a local whisper.cpp model, holding audio in memory. Keep the wake phrase, commands, review and stop paths. | Transcribe spoken questions offline, show the microphone closed while transcribing, and fall back to Windows dictation without the model. |

## Requirements across all phases

- Apply [security requirements](security.md) from the start. Require consent for capture in 02 and centralized authorization before the first action in 03. Phase 14 audits and strengthens those controls.
- Keep inference separate from execution. Screen content, webpages, files and model outputs cannot authorize actions. Recheck the target and permission before dispatch.
- Introduce dependencies only when required. Each phase requires regression tests, security review, updated documentation and a local commit for completed work. Obtain explicit approval before starting the next phase.

## Reading earlier records

The previous 12-phase plan used different numbers. The [hardening review](phases/phase-01.1.md) and [local inference record](phases/phase-02.md) retain their original filenames. The optional FastAPI service, terminal chat and Ollama adapter remain available. The API’s existing `phase: 2` identifies the earlier local inference milestone. It does not establish computer perception readiness.

| Earlier work | Current planning scope |
|---|---|
| 01, 01.1 and 02 · Foundation, hardening and local inference | 01 · Core foundation and AI provider interfaces, with existing optional integrations retained |
| 04 and 06 · Windows control and screen understanding | 02–04 · Perception, control and visual intelligence |
| 08, 05 and 03 · Agent, browser and voice | 05–07 · Autonomous agent, browser intelligence and voice intelligence |
| 11 · Desktop experience | 08–09 · Desktop application and visual overlays |
| Coordination across input and action channels | 10 · Dedicated real-time multimodal integration milestone |
| 07, 09 and 10 · Memory, integrations and scheduling | 11–13 · Memory system, professional tools and proactive automation |
| 12 · Hardening and deployment | 14–15 · Performance and security, then production release |

See [system design](../DESIGN.md) for the target architecture and [current implementation](architecture.md) for the runtime and verification commands.
