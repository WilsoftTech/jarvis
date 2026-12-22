# Phase 33 - Protect typed drafts during Talk

**Implementation 100% complete** for the development desktop.

## Using the chooser

Type a question and press Talk, or start typing while Talk is listening.
If the spoken question differs, the desktop shows the transcript above
the text box. Scroll the preview to read long questions. You can continue
editing your original text.

- **Keep draft** discards the transcript and keeps your latest edits.
- **Use dictation** replaces the box with the spoken question.

Either choice returns focus to the box. Neither sends a question, plans
a task or approves an action. Use Review or Do separately. During capture,
transcription and the choice, the panel blocks submission, including Enter.
Another Talk turn must wait until the choice is resolved.

A blank box still accepts dictation directly. Identical text requires no
choice. Dismissing the panel or triggering emergency stop clears both
texts. Discarded drafts cannot be recovered. The editor uses no local
storage and introduces no new dependencies or host permissions.

The change is in the development desktop. The 1.1.3 installer predates
the chooser. See [ADR 035](../decisions/ADR-035.md).

## Verification

Run `scripts/ci.ps1 -Check All` with the prepared offline toolchain. The
Edge tests use a stub host and synthetic questions at 442 by 640 and
380 by 540. They check editing, both choices, a 1,024-character preview,
stop, visibility changes and absence of submission or task calls.

On 22 December 2026 all 18 draft checks passed. Lock, dependency, lint,
format and build checks passed. Python passed 707 tests, desktop passed
16 and Rust passed 21. One dependency-absence test skipped and the optional
native panel test was ignored. No physical microphone session ran.

After a debug build with `scripts/desktop.ps1 -BuildOnly`, the command
`python -B -m scripts.measure_view --seconds 6` measured the real WebView2
at 150% scaling. Performance, Balanced and Cinematic used 8.0%, 26.2% and
52.3% of one core respectively. The reduced-motion sample included both
thinking and idle states. These short samples overlapped the regression
run and measure the panel at rest, not the chooser's incremental cost.
