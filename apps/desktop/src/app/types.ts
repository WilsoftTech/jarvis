// Host snapshot contracts. The Rust host owns every value. The view only displays them.

export type Phase = "ready" | "review" | "running" | "answer" | "failed" | "stopped" | "unavailable";
/** Question review: phase, review number, text. */
export type Snapshot = [Phase, number, string, route?: string];

export type Stage = "off" | "opening" | "wake" | "listening" | "transcribing" | "looking" | "speaking" | "closing";
/** Microphone turn: stage, result serial, result kind, result text, speak replies, level, preview,
 * hands-free, and the hosted model answering a live turn (empty for local). */
export type Hearing = [Stage, number, "" | "question" | "reply" | "notice", string, boolean, level?: number | null, preview?: string, handsfree?: boolean, route?: string];

export type TaskStage = "off" | "planning" | "running" | "closing";
export type StepStatus = "waiting" | "review" | "running" | "ok" | "failed" | "declined" | "expired" | "stopped";
/** App-control task: stage, serial, steps (text, status, note), step under review, outcome. */
export type TaskSnapshot = [TaskStage, number, [string, string, string][], number, string];
