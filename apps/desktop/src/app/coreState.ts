// Explicit state machine for the intelligence core. Pure, so it is tested without a browser.
import type { Phase, Stage, TaskStage } from "./types.ts";

export type CoreState =
  | "idle" | "listening" | "thinking" | "speaking" | "executing"
  | "awaiting_approval" | "success" | "error" | "disconnected";

export const CORE_STATES: readonly CoreState[] = [
  "idle", "listening", "thinking", "speaking", "executing",
  "awaiting_approval", "success", "error", "disconnected",
];

export interface CoreInput {
  /** False when the last host poll failed. */
  connected: boolean;
  phase: Phase;
  stage: Stage;
  taskStage: TaskStage;
  /** Statuses of the current task's steps, in order. */
  stepStatuses: readonly string[];
  /** Step under review, 0 when none. */
  reviewing: number;
  outcome: string;
}

/**
 * Maps host snapshots to one core state. Order is priority: a lost host is never shown as
 * working, a stop or review always wins over activity, and success needs a finished result.
 */
export function deriveCore(input: CoreInput): CoreState {
  const { connected, phase, stage, taskStage, stepStatuses, reviewing, outcome } = input;
  if (!connected) return "disconnected";
  if (phase === "stopped" || phase === "unavailable") return "error";
  if (phase === "review" || reviewing > 0) return "awaiting_approval";
  if (stage === "speaking") return "speaking";
  if (stage === "opening" || stage === "wake" || stage === "listening") return "listening";
  if (stage === "transcribing" || stage === "looking") return "thinking";
  if (taskStage === "planning") return "thinking";
  if (taskStage === "running" || taskStage === "closing") return "executing";
  if (phase === "running") return "thinking";
  if (phase === "failed") return "error";
  if (taskStage === "off" && (stepStatuses.length > 0 || outcome !== "")) {
    if (stepStatuses.some(s => s === "failed" || s === "expired")) return "error";
    if (stepStatuses.length > 0 && stepStatuses.every(s => s === "ok")) return "success";
    return "idle";
  }
  if (phase === "answer") return "success";
  return "idle";
}

/** How long success is shown before the core settles back to idle. */
export const SUCCESS_MS = 1600;

/** Success is a brief confirmation, not a resting state. */
export function settle(state: CoreState, msInState: number): CoreState {
  return state === "success" && msInState >= SUCCESS_MS ? "idle" : state;
}

/** Status line text. Words, not only colour, carry the state. */
export const coreLabel: Record<CoreState, string> = {
  idle: "Standby",
  listening: "Listening",
  thinking: "Processing",
  speaking: "Speaking",
  executing: "Executing",
  awaiting_approval: "Awaiting approval",
  success: "Complete",
  error: "Attention",
  disconnected: "Disconnected",
};
