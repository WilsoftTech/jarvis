# Phase 36 · Eyes: look at a window when asked

**Implementation · 100% complete** in the development build.

## Using it

Ask JARVIS to look, by Talk, hands-free or a typed question:

- “Look at my screen”, “What’s on my screen?”, “What am I looking at?”, “What do you see?”
- “Look at my screen and tell me what the error says”. The part after “and” or “then” becomes the question.

JARVIS says “Looking. This takes about a minute.” The panel shows **Looking at your window…**. It captures the window you are using once, in memory, and asks the local Qwen3-VL model about it. The answer is spoken, or shown for a typed question after the usual review. A typed look shows **Thinking locally…** while it runs.

JARVIS skips its own windows. With the panel open it looks at the window behind it. With the panel dismissed, for example in hands-free mode, it looks at the window in front. A minimized window, the lock screen or a secure desktop is never captured. If a window renders blank, for example protected video or some elevated programs, JARVIS says it could not look instead of guessing.

Mute, Esc, dismissal and emergency stop cancel a look. Cancelling cannot retract an image that local Ollama has already received.

## Limits

On the reference PC, running on battery, one look took 43–67 seconds. Ollama turns every image into about 1,050 tokens regardless of size, and the CPU spends almost all the time reading them. Capture takes about 3 seconds. A look is allowed 120 seconds of model time, and a spoken turn that looks may run for 240 seconds in total. Every other turn keeps its previous limits. A 2B model can misread small text or details. Treat answers as a description, not proof.

## Verification

- A controlled Notepad window containing a known number was captured in 3.3 seconds. The local model read the number correctly in 66.7 seconds, on battery.
- Fake-capture tests cover the fixed phrases, refusal of other text, capture output validation (a single PNG, size bounds, no extra fields), the fixed capture request, the missing API token, killing a stalled capture, typed and spoken routing, the spoken notice and looking stage, safe failure notices, and keeping legacy dictation on review.
- Host tests cover the looking stage, its 120-second limit, the 240-second total for turns that looked, its failure message, and keeping the preview and reply.
- `scripts/ci.ps1 -Check All` passed: 781 Python tests with the usual documents-extra skip, 16 Node, 25 Rust with the interactive test excluded, and the looking state in headless Edge at both window sizes.

## Remaining checks

Physical microphone use, multi-monitor and high-DPI capture, browsers with hardware acceleration and elevated windows were not tested. Timing on mains power was not measured. No installer was rebuilt in this phase. See [ADR 041](../decisions/ADR-041.md).
