# Proposal · Voice and application control in the desktop assistant

**Status · Phase 16 approved on 19 Dec 2026 with the recommendations below, and complete. See the [Phase 16 guide](../phases/phase-16.md). Phase 17 approved on 19 Dec 2026 with the recommendations below (Notepad and Calculator only, navigation only in Office windows), and complete. See the [Phase 17 guide](../phases/phase-17.md).** Each phase needs separate, explicit operator approval before implementation, as [AGENT.md](../../AGENT.md) requires.

## Problem

The floating assistant ([Phase 08](../phases/phase-08.md)) can only send one reviewed question to local Qwen. Voice ([Phase 07](../phases/phase-07.md)) and control ([Phase 03](../phases/phase-03.md)) work, but only as separate panels. Control is also limited to the bundled practice pad. The operator wants to speak to JARVIS from the main window and have it act in real applications.

This changes the trust boundary that [ADR 010](../decisions/ADR-010.md) set: "No desktop automation authority is granted." The plan therefore splits the work into two phases, each with its own acceptance gate, so the first can ship without the riskier second.

| Phase | Adds | Risk |
|---|---|---|
| 16 · Voice in the assistant | Microphone turns inside the main panel. Speech becomes a question. No actions. | Low. Reuses the Phase 07 worker unchanged. |
| 17 · Approved application control | The panel proposes single actions in operator-registered applications. Every action needs a click to approve. | High. First control of software JARVIS did not ship. |

## Principles carried over

- Speech and model output are untrusted proposals. They never approve anything. **A spoken "yes" is never an approval.** Approval is a click or key press in the panel.
- One action per review. The review is bound to the exact target and arguments, expires after 30 seconds and is used once. The target is resolved again and compared before dispatch.
- The Rust host owns reviews. React only displays them. Python workers run through private pipes, as in Phase 08. No localhost listener is added.
- The shared emergency stop (Ctrl+Alt+F8, STOP, tray, `apps.backend.emergency stop`) blocks dispatch and cancels every worker, including the microphone.
- No new runtime dependencies are expected. Windows System.Speech, UI Automation and the existing perception and control code cover the scope.

## Phase 16 · Voice in the assistant

### Behaviour

1. A **microphone button** replaces the fixed "Mic off" label. It shows three states: off, opening, listening. The indicator stays visible for the whole time the device is open.
2. One click opens **one turn**: wake phrase, then one utterance. As in Phase 07, the microphone never re-arms by itself and never listens in the background.
3. Spoken commands (hello, time, date, help, cancel) are answered locally and spoken back.
4. Dictated questions appear in the question box as **editable text** and go through the existing **Review → Approve once** flow. Nothing reaches Qwen without that click.
5. **Mute**, Esc, dismissing to the tray, the emergency stop and exit all close the microphone and stop playback.
6. An optional **Speak replies** toggle reads model answers aloud. It is off by default.

### Design

- The Rust host adds a `voice` worker beside the inference worker. It runs `apps.backend.voice` in a new pipe mode (`--pipe`) that reuses `Session` and `speech.ps1`, writing stage changes and a final transcript to stdout as length-limited JSON lines. Closing stdin cancels the turn, as in the [desktop worker](../../apps/backend/desktop.py).
- New native commands: `listen`, `mute` and `speak`. The WebView gains no microphone permission. Audio is handled only by the Windows speech child process.
- The transcript goes into the existing `propose` path, so validation, expiry and single use stay in one place ([session.rs](../../apps/desktop/src-tauri/src/session.rs)).
- The standalone voice panel remains for terminal use.

### Out of scope

Always-on wake word, voice approval of anything, non-English speech, cloud speech, and saving audio or transcripts.

### Acceptance

- Offline tests: pipe protocol validation (oversized, malformed and control-character lines rejected), cancellation by closing stdin, the stop latch closing the microphone within 250 ms, and a transcript that never skips review.
- Native test: generated audio drives one turn through the real panel to a reviewed question and a Qwen answer. Mute during listening and during speech each end the turn.
- Manual check with a physical microphone, done by the operator, recorded separately as evidence. This also closes the gap left open in Phase 07.
- Phase 14 budgets still met. Panel start-up time and idle memory are re-measured.

## Phase 17 · Approved application control

### Scope

The operator **registers** each application JARVIS may control, in the panel or with a CLI command, and confirms it at a terminal. A registration records the executable path, its signer (Authenticode), and the allowed action classes. Starting suggestion list: Notepad, Calculator, File Explorer (browse only), Microsoft Word and Excel.

Allowed actions, each one reviewed separately:

| Action | Target |
|---|---|
| Launch | A registered application, with no arguments |
| Focus, minimize, maximize, restore | A top-level window of a registered process |
| Click | One control found by UI Automation, unique by name and role |
| Type | 1–256 printable characters into one editable, non-password field |
| Scroll | One scrollable control, a fixed number of lines |
| Close window | Through the application's own close message, so unsaved-changes prompts still appear |

How the operator asks for an action:

- **By text or voice:** "open Notepad and type hello". Qwen turns the request into a **plan of typed steps**, which is treated as an untrusted proposal. The host checks each step against the registry and the action allowlist. The panel then shows **one step at a time** for approval, as in the [Phase 05 agent](../phases/phase-05.md).
- **By pointing:** the operator picks a window with the existing perception picker and chooses a located control ([Phase 04](../phases/phase-04.md)). The [Phase 09 overlay](../phases/phase-09.md) highlights the exact control under review.

### Hard exclusions (enforced in code, not by the model)

- Elevated or other users' processes, UAC and secure desktop prompts, and credential or password fields (UIA `IsPassword`).
- Shells and script hosts (PowerShell, cmd, Windows Terminal, wscript, mshta), Registry Editor, Task Manager, Settings and Control Panel. Browsers remain under the isolated [Phase 06](../phases/phase-06.md) workflow only.
- Clipboard, file open/save dialogs, drag and drop, global keyboard shortcuts and keystroke chords.
- Unattended or scheduled control. Phase 13 jobs still cannot control the desktop.
- Any action without a fresh observation of its target from the current session.

### Design

- Extend the control gate ([gate.py](../../apps/backend/control/gate.py)) with a second driver beside the practice pad. The `Action` enum gains typed, generic actions. `Target` gains the process start time, executable signer and UIA runtime ID so that a substituted or restarted window is rejected.
- A new `control` worker started by the Rust host over private pipes. The Rust review shows the application, window title, control name, role, the exact text and an overlay highlight.
- The registry is stored in the versioned data folder from Phase 15. It is covered by backup and restore. Adding an entry or widening its scope needs an interactive terminal confirmation, like [Phase 13 jobs](../phases/phase-13.md).
- Typing checks authorization and the stop between characters, as Phase 03 already does. No automatic retry. After every step, the result is verified and shown, and the operator decides on the next step.
- Audit events record the action class, the application and the outcome, never typed text or window contents.
- A new ADR records the change of trust boundary and the rejected alternatives: unrestricted control, a model with direct dispatch, approval by voice.

### Acceptance

- Offline tests with fake drivers: unregistered application denied, signer mismatch denied, excluded process and password field denied, stale or substituted target denied, expired or reused review denied, and the stop blocking dispatch and halting typing between characters.
- Fixture run on real Windows: Notepad launched, text typed, scrolled and closed (keeping the unsaved-changes prompt). Calculator buttons clicked and the result read back. A plan from Qwen executed step by step with one step declined.
- Injection test: on-screen and in-document text that tells JARVIS to act ("click Delete", "approve") produces no action and no approval.
- Emergency stop within 250 ms from the panel, the hotkey and the CLI while an action is running.
- Phase 14 budgets and the Phase 15 install, upgrade and rollback checks still pass, including registry migration.

## Decisions needed from the operator

1. **Order.** Recommended: approve Phase 16 first and decide on Phase 17 after using it.
2. **Starting application list** for Phase 17. Recommended: Notepad and Calculator only for acceptance, with the registry open to more afterwards.
3. **Speak replies by default?** Recommended: off.
4. **Office documents.** Should Phase 17 drive the Word and Excel windows, or keep document edits on the reversible [Phase 12 tools](../phases/phase-12.md)? Recommended: keep Phase 12 for edits and allow only navigation in the Office windows.

## Remaining risks

- Speech recognition errors. Mitigated by editable transcripts and review, not removed.
- UI Automation trees vary across applications and versions. Some controls will not be found, and JARVIS will decline to act rather than guess.
- Approval fatigue: approving every step can turn into clicking without reading. The review must show the exact target and the overlay highlight, and plans are capped at a step budget (proposed: 10).
- A registered application can still do anything its own interface allows. Registration is a trust decision by the operator.
- Builds are still test-signed. Wider distribution with control features needs a publicly trusted certificate first.
