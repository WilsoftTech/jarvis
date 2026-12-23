# Security boundaries

## Offline payload review

Run [the checkout verifier](phases/phase-28.md) from a trusted checkout
and environment. Establish the expected version and manifest digest separately
from the directory being checked. Use a stable snapshot with trusted parent
directories and no concurrent writers. The checker reads program files under
`app` and `runtime`. It rejects redirected roots and checks manifest identity
before and after scanning. A writer racing the scan can invalidate the result.
Desktop binaries, the uninstaller, Windows trust and user data are outside
the manifest. Keep signature and lifecycle checks separate.

## Windows production signing

Only the offline plan is authorized for Phase 26 verification. A live build
requires separate approval for key use and sending digests to the selected
timestamp service. Windows trust checks can also contact certificate services.
Keep keys in the Windows certificate provider. Never put secrets in the
timestamp URL, build arguments, logs or source tree.

Use a trusted, isolated build account, checkout, SDK, dependency cache and
output tree. The callback accepts only the desktop, versioned installer,
five named plug-ins in the expected directory and an NSIS temporary
uninstaller in the private scratch directory. These
checks assume no concurrent writer. Local trust can include private roots.
Validate the publisher and timestamp independently on clean Windows before
considering distribution. See [ADR 028](decisions/ADR-028.md).

## Phase 01 local storage

The explicit foundation check stores only a singleton ID, public application version and UTC check timestamp in data/foundation.sqlite3. The file is ignored by Git and readable by processes with filesystem access. It is not encrypted. Do not store credentials or conversation data in this table. SQLite writes use bound values. Keep the data directory under operator control.

## Optional HTTP service hardened in Phase 01.1

The operator, working tree, interpreter and installed packages are trusted. Other local processes can read the two public endpoints without authentication. The launcher permits only 127.0.0.1 and ::1, disables proxy headers, access logging and WebSockets, and validates settings before starting Uvicorn. Launch through the documented script. An independently configured ASGI host can choose a different listener or logging policy.

Keep secrets out of all six settings. The dotenv reader never expands variables. Public name validation rejects dollar-prefixed references, braced and command expressions and percent-delimited variable names. Other fields accept narrow formats. Keys are compared without case distinctions and duplicates fail even if an override exists. Missing files and omitted keys use defaults. Syntax errors report a line, invalid values report known field names. Unknown names, raw inputs and paths are excluded from launcher errors. A literal secret deliberately assigned to a public field would still be public.

The launcher prints a validated local address and configures JSON records containing only UTC time, standard severity and an allowed event. Application lifecycle is distinct from socket readiness. Address-in-use or unavailable-address errors from the server become server_bind_failed. A confirmed lifespan startup failure becomes server_startup_failed. Other unknown errors become server_error and unknown lower-severity messages become server_event. No general message text, arguments, traceback, request payload or extra fields are serialized. This controls the configured handlers only. It cannot detect all secrets or sanitize third-party output, direct prints, alternate handlers or a compromised process.

## Existing local inference and private API

Generate a fresh 256-bit bearer token for each private API session. The process-only JARVIS_API_TOKEN must never be added to dotenv, source, command arguments, logs or version control. Keep the session short and terminate the server to revoke the token. A missing token leaves /api/v1/ask unregistered. An invalid token format stops startup. The route checks a single Authorization header in constant time before reading the body. No query credentials, browser CORS grants, persistence or client-specified model destinations are supported.

The operator controls both local processes. Credentials in process environments can be read by sufficiently privileged software and inherited by children. Other local processes can contact Ollama directly. The JARVIS token protects this API only. Trust the runtime and host before entering private data. A digest check detects unexpected tags but cannot authenticate a compromised local daemon or prevent a tag swap between requests. The adapter ignores proxies, refuses redirects and targets a single local model. No account isolation, sandboxing or control over Ollama's own logs is implied.

The configured handler discards failed writes to avoid Python's raw-record fallback. Lost diagnostics are possible. The terminal strips control characters and never executes generated text. API consumers must render untrusted text safely.

## Computer perception

The local operator authorizes one read through the [picker](phases/phase-02-perception.md). Display geometry loads at startup. Selection reads process identity, window handle and bounds. Inspection and preview are separate approvals. The worker checks the foreground handle, process ID and start time, thread, process name and bounds before and after observation. No desktop-wide fallback, global input hook, automatic retry, image file, model call or network listener is used.

Cancel, close or timeout invalidates pending reads and terminates the current worker. Cancellation cannot undo a completed native read. A window may change content without changing identity. UI Automation filtering does not mask pixels in the separate preview. Other local software may see the preview. Temporary data is released without a guarantee of secure memory erasure. The operator and local programs are trusted. The worker protocol is internal, not a security boundary against arbitrary local code. Do not expose it to model output or remote callers.

## Visual analysis

**Locate once** requires its own selection and authorizes both accessibility and a whole-window render. Even filtered or password areas may be present in the in-memory bitmap. Use only safe windows. The worker returns control metadata and contrast counts without a preview, text or pixel arrays. Layout changes and exhausted traversal budgets invalidate the read. Providers may misrepresent controls and rendered content can change during sampling. Locations are untrusted observations and never confer permission to act.

## Visual overlays

**Guide once** uses the same selection and combined read as **Locate once**, then draws in a separate click-through window for up to 30 seconds. It reads only the bounds and class of approved child handles. It never moves the system cursor, injects input, hooks the keyboard or takes focus. The two hotkeys are registered only while the guide is visible. Revocation kills the overlay process. Highlights are untrusted observations and cannot authorize an action. Other software can see the overlay on screen.

## Real-time coordination

The engine adds no capture, microphone, model or action authority. Callers bring their own approved sources and dispatch functions. A proposal needs a fresh observation from the current epoch and is consumed once. Interruption is not the emergency stop. It cancels queued and pending work and aborts a running gate dispatch between effects. Delivered effects remain. In the supervised agent it ends the task without latching the stop. Every step still needs its own approval, and the target is resolved again and compared with the review before dispatch. Observation payloads are hidden from object representations, and the one engine log event carries no content. The resource sampler reads only memory and CPU counters.

## Memory

Memory is opt-in. Preferences are saved only by an explicit CLI command, and task history only when the agent panel box is ticked. Each scope accepts one origin, and model output cannot write memory. Reads and deletes go through a view bound to one owner and fixed scopes, filtered before ranking. Records are immutable. Forgetting deletes the record, its full-text entry and its vector in one transaction with secure delete, so the text does not stay in the database file. Journals, backups and SSD remnants are outside that guarantee. Text resembling credentials is refused, but detection is pattern-based. Log events carry no content. With semantic search on, saved text and queries go to the digest-pinned embedding model in local Ollama over loopback. The adapter checks the model before sending, ignores proxies and refuses redirects. Use `--no-semantic` to keep text out of Ollama. Vectors are untrusted and validated before storage. The owner is a logical label, not an operating-system boundary. Any process running as the user can read the file.

## Professional tools

File tools reach one operator-named folder. Paths are resolved and compared with their own names. Links, junctions, hard links, short-name aliases, alternate streams, device names, the JARVIS state folder and writes into `.git` are refused. Every write, delete, undo and connector call needs approval bound to a digest of hashes, rebuilt from fresh state just before dispatch. Changes keep backups so they can be undone. Backups stay unencrypted in `.jarvis-tools` until the operator deletes it. Office and PDF files are untrusted. Packages are size- and ratio-limited and DTDs are refused. PDFs are parsed in a worker that is killed after 30 seconds.

Git runs read-only without a shell, with fsmonitor, external diff, text conversion, pagers and hooks disabled. Repository configuration is otherwise honoured, so use trusted repositories. MCP servers start only from the operator's registry, by absolute `.exe` path, with a minimal environment. Only listed tools are callable. Workspace content is sent only as an explicit attachment to a tool approved for `workspace_text`. Server requests for sampling, roots or elicitation are refused. Tool descriptions and results are untrusted. An approved server runs with the operator's rights and is not sandboxed.

## Phase 03 control boundary

Only the interactive control and supervised agent panels can request actions in the shipped application. Each confirmation covers a fixed launch or one action on the current child, with the exact text, window, control, rectangle and maximization state. Reviews expire after 30 seconds and are consumed before dispatch. Messages address native pad controls directly. Pointer movement checks the visible hit target and mouse buttons. The stop latch blocks later work even if a dialog remains open.

The operator, interpreter, local code and Windows session are trusted. These Python interfaces cannot contain arbitrary local code. Windows checks and effects are separate calls. A concurrent change can race the final check. Avoid interacting with the pad or mouse during dispatch. A stop cannot reverse a launch, movement or delivered message. Keep secrets out of the panel, confirmation dialog and disposable editor. See [remaining limitations](phases/phase-03.md).

## Supervised agent

The planner accepts only a printable practice note and two boolean options. It cannot import an external plan or adopt an existing window. Starting a task grants no action permission. Every approval binds one live review. Tasks expire after 90 seconds including review time. A failed post-action read may be retried once against the same target. No dispatch is retried. Decline, close or emergency stop prevents further work. Previously delivered effects may remain. The terminal receives allowlisted event names with time and severity. Note text and target identifiers remain visible in the local review UI and are excluded from audit events.

## Offline browser practice

The browser panel is the only browser entry point. Each run opens a separate headless Edge process with a fresh offline context, disabled page JavaScript, blocked service workers and downloads disabled. No existing profile is attached. No caller URL, credentials, file upload, page-supplied permission, generated script or remote debugging port is accepted.

Three distinct approvals cover the form navigation, field fill and cross-origin POST. The request handler checks the frame, method, exact URL, body, approval lifetime and single-use state. It never forwards a request. A blocked request stops the workflow. The approved receipt is local and cannot establish delivery to any real service. Do not use production data. Browser software and local machine policy remain trusted. This is application-level isolation, without a host firewall or a guarantee of secure erasure of temporary files.

## Voice and microphone consent

Manual Talk requires an explicit panel button. A wake phrase is a recognition filter, never proof of identity. Other nearby voices or playback can trigger it during the listening interval. The indicator covers device startup and listening. Mute, Esc in the focused panel, minimizing and closing cancel the turn. Outside desktop hands-free mode, no automatic rearming or background listening is supported. Automatic hands-free startup requires a saved opt-in (see below).

The worker uses Windows desktop speech locally. JARVIS writes no audio or transcript files and does not log recognized content. A spoken question, command or rejected attempt can display up to 96 characters locally for eight seconds. Nearby people may see this text. The preview has no route to the editor, approval or task execution. Mute, hide and stop clear it. Pressing desktop Talk authorizes one local answer, including loopback generation from recognized speech and audible playback. Nearby speech may be sent to local Ollama during this window. Typed questions and the standalone Phase 07 panel still use review. Cancellation cannot retract text already sent or audio already played. Device buffers, Windows speech components and Ollama remain trusted. Spoken replies may be audible to bystanders. Keep secrets out of voice turns.

## Desktop assistant

The [model chooser](decisions/ADR-044.md) adds an explicit external text route. The native host checks a matching destination and review ID, visible panel and clear emergency state. The worker accepts only fixed HTTPS providers and validated model IDs, ignores environment proxies, refuses redirects and has no fallback. API replies have no tool or approval authority. Images never enter this route. Speech enters it only after the operator chooses a hosted model for voice. Then anyone nearby who says the wake phrase can send a question to that provider without review and incur charges. Up to three earlier questions and answers from the same hands-free session go with it. The WebView profile stores this choice, so protect that profile. Clear the voice checkbox in Settings to keep speech local. See [ADR 047](decisions/ADR-047.md). Provider billing, onward routing and retention apply. Closing the pipe cannot recall text already sent.

Pasting a distinctive key into the labelled API key field requests a read-only check at the inferred provider. Other formats need an explicit provider check. Jarvis never tries multiple providers. The worker checks provider metadata with redirects and environment proxies disabled. Only validated model IDs and fixed status values return. A saved key is checked on request. Save and Use check again. Access to a catalog does not guarantee permission to generate. See [ADR 045](decisions/ADR-045.md).

The masked key field passes a new key to a fixed helper over IPC and stdin. Generic Windows credentials persist for the current Windows user on this machine. Other programs running as that user may access them. The view receives only saved or missing status on lookup. Remove the credential in Settings and revoke a compromised key at its provider. Local removal cannot revoke an issued key.

The trusted embedded UI can propose one question and decide its current review. The Rust host validates the question and binds the decision to a single-use request ID with a 30-second expiry. The approval command takes no replacement prompt. The WebView has no shell, filesystem or general HTTP plugin. Replies are rendered as text. The executable expects a trusted development checkout and virtual environment. Never run it elevated.

The worker receives the question on stdin. Dismissal, cancellation, emergency stop and exit close the pipe. Old replies cannot update a later turn. Emergency stop latches the shared stop for every JARVIS process until the operator clears it, and the assistant also stops when another process latches it. It cannot recall a question already sent to Ollama or stop a separately launched panel. No transcript database is created. Windows and WebView2 may retain profile data and the host creates an empty per-user instance lock.

The Phase 18 view adds no command, permission or CSP source. It stores only display preferences (quality, motion, startup) in WebView storage, never questions, replies or transcripts. Fonts and the 3D engine load from the app. The core's state is derived from host snapshots and cannot approve, start or stop anything. The WebView still has no microphone access; listening and speaking animate from the host's stage.

## Real-time measurements

The geometry worker accepts only a display enumeration request. It returns monitor rectangles and primary flags. The speech stream accepts only fixed command fixtures and always synthesizes audio in memory. Neither stream accepts a target, a microphone request or a playback request. A cancelled stream closes its pipe and terminates its worker. The benchmark records actions in memory and has no dispatch authority over Windows.

## Voice in the desktop assistant

Only the Talk button starts a turn, and only while the panel is visible and ready. The Rust host chooses the worker request. The view cannot choose a request, a device or test audio. Worker output must match the allowed event types with bounded printable text, or the turn closes. Output from a muted, stopped or earlier turn is discarded. Desktop Talk uses only the bounded text generator. There is no tool access. It never submits the editor or issues a review decision. Speech cannot approve. A spoken request that starts with a fixed action phrase and names a registered app can start planning (see below), but it has no route to a step decision or an executor. Mute, Esc, dismissal, exit and the emergency stop close the worker's input. The host closes the turn's Windows job to stop a blocked worker and its speech children. Deadlines also bound stalled turns. Only a clean exit can publish a result in the panel. Invalid microphone buffers discard the turn and recovery requires another Talk click. The worker also watches the shared stop. The mic-off processing stage starts after capture closes and includes local inference. Whisper keeps audio in memory and loads only the pinned, checksum-verified model by path, so it never downloads at runtime. Only `apps.backend.voice.whisper fetch` downloads it, on request. Talk speaks replies automatically. Typed answer playback remains opt-in. The Phase 07 consent and privacy rules apply: no audio or transcript files, no logged content, and bystanders may hear replies.

Hands-free is the only mode in which the microphone stays open between turns or after dismissal. It defaults off. The home button enables it now and on future launches. Settings offers separate session and startup controls. The WebView profile stores the startup flag, so protect that profile against local modification. Mute ends the session. Disable automatic startup separately. See [ADR 043](decisions/ADR-043.md). The host accepts it only while the panel is visible, not minimized and ready, with no task running. A typed task cannot start while it is on; a spoken task can (see below). Between questions, the speech child matches “Hey Jarvis” against competing greetings and reports no rejected audio or text. The 0.30 cutoff improves sensitivity and may increase false wakes. Numeric microphone levels are visible during wake and question capture. They cannot renew a deadline. See [ADR 046](decisions/ADR-046.md). A wake match leads to one direct turn under the Talk rules above, then the worker returns to the wake grammar. Only a live wake stage from an explicitly started hands-free worker renews the host deadlines and event budget. Any transcript, preview, reply or out-of-stage level line from it closes the session, so no recognized content reaches the panel. The tray tooltip shows the mode. Mute, Esc in the panel, the checkbox, the tray mute item, saying “stop listening”, emergency stop and exit end it. While it is on, anyone nearby or any playback that says “Hey Jarvis” can send a short question to the model chosen for voice and hear the answer. See [ADR 039](decisions/ADR-039.md).

## Looking at a window

Only a fixed phrase in a Talk, hands-free or approved typed question starts a look, and each look captures one window once. The capture runs in a separate PowerShell child without the API token. It never captures JARVIS's own processes, minimized or cloaked windows, or anything when no foreground window exists, such as the lock screen or a secure desktop. Near-black captures are refused. The image stays in memory, is checked as a single PNG of bounded size and goes only to the pinned local model on loopback. It is not written, logged or kept. Text in the image is treated as content, never as instructions. A look has no route to actions or approval. Whatever the window shows, including private content, reaches local Ollama. In hands-free mode, bystanders can request a spoken description of the window in front. Cancellation cannot retract an image Ollama has already received. See [ADR 041](decisions/ADR-041.md).

## Spoken app tasks

A Talk or hands-free sentence becomes a task request only if it starts with a fixed action phrase and names an app in the operator's registry. The worker sends one request of at most 512 characters. The host takes it once, discards it on mute, stop or close, brings the panel forward and uses the typed **Do** path, after the same request and emergency checks. The voice protocol has no step decision. Each step still needs a click in the visible panel within 30 seconds, and the step command refuses a hidden panel. Anyone nearby, or audio playback, can make a plan appear, but nothing runs without that click. Legacy dictation and generated fixtures never produce tasks. See [ADR 042](decisions/ADR-042.md).

## Application control

Only applications registered at an interactive terminal can be controlled. A registration records the program's path, its Authenticode signer or Windows package family, and its action classes. It is refused for shells, script hosts, system tools, browsers and JARVIS itself. Office programs may only be launched, arranged and scrolled. A registry that does not validate stops all control. Local programs that can write the data folder can change the registry, as they can the other stores.

A task starts only from the visible panel. The model sees the request and the registry, never the screen, and its plan is checked against the registry before anything is shown. The Rust host puts one step at a time under review. A review is decided once, by a click, within 30 seconds. Speech, model output and window or document text cannot approve. Each step's target is observed fresh, outlined, and observed again before dispatch. It must be a window this task opened, in a process that is not elevated, with the same start time. The control must be one enabled match, never a password or read-only field. Typing goes only into empty fields or JARVIS's own text, one checked character at a time, through messages addressed to that field rather than global input. Decline, refusal, failure, timeout, Esc, dismissal, the panel stop, Ctrl+Alt+F8 and the shared stop end the task. Nothing is retried automatically.

Registration is a real trust decision: clicks can reach anything a registered program's interface offers, including its dialogs. Audit events record action classes and outcomes, never requests, typed text or window content. The worker passes window text only to the panel, for a read step the operator approved.

## Background automation

Scheduled jobs can only show reminders or count search matches in an approved workspace. They cannot write files, control the desktop, call connectors or contact the model. Adding a job or restoring its permission needs an interactive terminal review. Each run rechecks a digest of the approved job, the workspace path, pause, quiet hours, stop and cancellation, and any mismatch is denied. Runs are claimed before dispatch and never repeated after a crash. Only the operator can start the runner, which holds an instance lock and registers nothing at startup. The database holds reminder text and search queries in plain form. Logs and run history do not. Local programs that can write the data folder remain trusted not to delete jobs. Toasts may be visible to anyone near the screen.

## Shared emergency stop

`data/emergency.stop` latches one stop for every JARVIS process in the checkout. Its presence, or a path that cannot be inspected, blocks new work. Running processes notice within 50 ms and cancel their workers. Only an interactive `clear` removes it. Closing a panel and declining a review stay local. The stop cannot recall work already handed to Ollama, an approved connector server or the audio device. Local programs with write access to the data folder can latch or clear it. Child processes started by JARVIS receive no `JARVIS` variables.

## Installed release

Candidate review relies on a trusted checkout and an independently selected
[candidate record](releases/1.1.1.json). Treat the VM report as local evidence.
Anyone who can alter that report can fabricate results. Reviewers should run
the lifecycle themselves on a trusted host. The summary excludes guest logs
and never grants signing, deployment or publication authority.

The installer is per user and needs no elevation. It downloads nothing, and the bundle skips WebView2 installation. Program files are trusted as installed. `release verify` detects damaged, missing or extra files against the manifest. A local program that can write the install folder can also rewrite the manifest, so verification is not a defence against it. The executable, uninstaller and installer are signed with a self-signed test certificate, thumbprint `08F21E118597DC285E7179944E442ED879476C1F`. Its private key cannot be exported and stays on the development machine. On 19 Dec 2026 the operator approved publishing the test-signed 1.0.0 installer on the project's public GitHub releases page as a test release. Publish a test-signed build only if it passed the fresh-system lifecycle check, only through a draft the operator reviews and publishes, and only with a test-signed warning, its checksum and the public certificate. A release page can be changed by anyone with write access to the repository, so check the signer against the thumbprint recorded here, not against the certificate file beside the installer. Importing the certificate into the trusted roots makes a machine trust anything signed with that key, so do it only on test machines. A publicly trusted certificate is still needed before JARVIS is offered as a supported release. The bundled runtime fixes its module path and ignores Python environment variables.

Data lives in `%LOCALAPPDATA%\com.wilsoftlabs.jarvis`. Backups there hold the same plain-text memory, job and connector data as the live stores, and are never deleted automatically. Deleting data on uninstall removes them. A restore needs the shared stop latched and an interactive confirmation, and saves the replaced data first. Local programs running as the user can read, change or delete all of it.

## Phase 20 installed workers

The 1.1.0 installer has the Phase 16 and 17 workers and the optional speech runtime.
The model is separate from program files. Only the explicit fetch command contacts
the model host. Import and fetch both check the pinned size and SHA-256 before
replacing a model. Each new worker verifies the model locally. A missing or invalid
model selects Windows speech. Registration and approval are unchanged. The installer
imports no application grants from a checkout. Test signing confers no authorization
to publish 1.1.0.

## Windows continuous integration

Treat pull request code, dependencies and generated installers as untrusted. The Windows
workflow uses a disposable hosted runner, read-only repository access, commit-pinned
actions and checkout without persisted credentials. Keep signing material, developer
settings, real app grants and model files off the runner. Run the unsigned installer
only in a disposable environment with an empty profile. The environment checks prevent
accidental use on a developer PC. They cannot isolate hostile code. Never run an
untrusted contribution on a personal or self-hosted runner. No signing, deployment,
model interaction or artifact upload is part of this job.

## Mandatory invariants across all phases

The [roadmap](ROADMAP.md) places consent checks before screen capture in Phase 02 and authorization and emergency cancellation before computer control in Phase 03. Apply them to every later action channel. Phase 14 evaluates enforcement and reliability before the Phase 15 release.

1. Separate model inference from execution. Model output is an untrusted proposal.
2. Route every computer action through one centralized authorization gate, including scheduled and integration requests.
3. Loopback limits network reach. Never use it as proof of identity.
4. Authenticate and authorize clients before exposing private inference endpoints.
5. Treat screen content, OCR, webpages and tool output as untrusted data. They cannot grant permissions.
6. Require cancellation, deadlines and execution budgets for actions. Bound retries and steps and verify outcomes.
7. Require explicit human authorization for destructive, financial and externally consequential operations. Bind consent to the exact target, arguments and scope. Expire it on change and recheck before dispatch.
8. Never silently enable cloud inference or transfer private inputs externally.
9. Continuous capture requires explicit user activation, visible status, immediate revocation and bounded retention.
10. Desktop control must provide an immediate independent emergency stop that blocks dispatch and cancels active workers.

These rules apply as features arrive. The practice pad has no model-facing executor. Since Phase 17 the model can propose application steps, but each one is checked and approved before a separate executor runs it. No persistent credential store or capture service exists today. The Phase 11 memory file holds only opt-in preferences and task outcomes.
