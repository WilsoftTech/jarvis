// Interface copy. Kept together so wording stays consistent and reviewable.
import type { Phase, Stage } from "./types.ts";

/** Model the bundled worker uses. Shown as a fact of this build, not a selectable provider. */
export const MODEL = "Qwen3-VL 2B";

export const labels: Record<Phase, string> = {
  ready: "How can I help?", review: "Send this question?", running: "Thinking locally…",
  answer: "Local response", failed: "Request unavailable", stopped: "Emergency stop active", unavailable: "Data unavailable",
};

export const voiceCue: Partial<Record<Stage, [string, string]>> = {
  opening: ["Opening microphone…", "Wait for the prompt before speaking."],
  wake: ["Say “Hey Jarvis”", "Wait for “Speak now” before asking your question."],
  listening: ["Speak now", "Ask your question."],
  transcribing: ["Processing…", "Microphone off. Preparing an answer."],
  looking: ["Looking at your window…", "This takes about a minute. The image stays on this PC and is not kept."],
  speaking: ["Speaking…", "Mute stops playback."],
};

export const mic: Record<Stage, string> = {
  off: "Mic off", opening: "Opening…", wake: "Mic on",
  listening: "Mic on", transcribing: "Mic off", looking: "Mic off · Looking", speaking: "Speaking", closing: "Closing…",
};

/** Step marks and words: state is never carried by colour alone. */
export const stepStatus: Record<string, [mark: string, word: string]> = {
  waiting: ["○", "Planned"], review: ["◆", "Awaiting approval"], running: ["◐", "Executing"],
  ok: ["✓", "Completed"], failed: ["✕", "Failed"], declined: ["–", "Declined"],
  expired: ["⌛", "Expired"], stopped: ["■", "Stopped"],
};

export const guide = [
  { anchor: "header", title: "Move the assistant", hint: "Drag the JARVIS title to place the panel anywhere on your displays." },
  { anchor: "question", title: "Review before sending", hint: "Type a question below. Review shows the exact text before you approve or deny it." },
  { anchor: "question", title: "Let JARVIS act", hint: "Do asks local Qwen for a short plan in apps you registered. You approve each step on its own, and the control is outlined on screen first." },
  { anchor: "mic", title: "Talk to JARVIS", hint: "Press Talk, wait for “Speak now” and ask. The model chosen for voice in Settings answers aloud without review. Your draft stays separate. Mute ends the turn." },
  { anchor: "stop", title: "Stop a request", hint: "Emergency stop cancels this request, stops every JARVIS window and stays on until you clear it from a terminal." },
  { anchor: "close", title: "Keep JARVIS nearby", hint: "Dismiss clears your turn and hides the panel. Click the tray icon to bring it back." },
] as const;
