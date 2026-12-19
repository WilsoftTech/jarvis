// Visual parameters per core state. The engine eases toward these, so changes never jump.
import type { CoreState } from "../app/coreState.ts";

export interface Look {
  /** Primary and secondary colours, hex. */
  a: string;
  b: string;
  /** Overall emission, 0–1. */
  glow: number;
  /** Rotation and flow speed. */
  speed: number;
  /** Noise deformation of the shell. */
  amp: number;
  /** Breathing depth and rate in hertz. */
  pulse: number;
  rate: number;
  /** Particle orbit speed and spread. */
  orbit: number;
  spread: number;
}

export const LOOKS: Record<CoreState, Look> = {
  idle:              { a: "#00A8FF", b: "#22D3EE", glow: 0.55, speed: 0.25, amp: 0.05, pulse: 0.025, rate: 0.3, orbit: 0.25, spread: 0.2 },
  listening:         { a: "#22D3EE", b: "#7DF3FF", glow: 0.9,  speed: 0.5,  amp: 0.13, pulse: 0.06,  rate: 1.4, orbit: 0.5,  spread: 0.8 },
  thinking:          { a: "#00A8FF", b: "#8B5CF6", glow: 0.8,  speed: 1.3,  amp: 0.09, pulse: 0.035, rate: 2.0, orbit: 1.6,  spread: 0.5 },
  speaking:          { a: "#22D3EE", b: "#00A8FF", glow: 0.95, speed: 0.6,  amp: 0.15, pulse: 0.07,  rate: 2.6, orbit: 0.6,  spread: 1.0 },
  executing:         { a: "#00A8FF", b: "#8B5CF6", glow: 0.85, speed: 0.9,  amp: 0.08, pulse: 0.03,  rate: 1.1, orbit: 1.1,  spread: 0.4 },
  awaiting_approval: { a: "#FBBF24", b: "#F59E0B", glow: 0.7,  speed: 0.2,  amp: 0.04, pulse: 0.045, rate: 0.8, orbit: 0.2,  spread: 0.1 },
  success:           { a: "#34D399", b: "#22D3EE", glow: 1.0,  speed: 0.4,  amp: 0.07, pulse: 0.08,  rate: 1.8, orbit: 0.5,  spread: 0.6 },
  error:             { a: "#F87171", b: "#B91C1C", glow: 0.55, speed: 0.15, amp: 0.035,pulse: 0.02,  rate: 0.5, orbit: 0.12, spread: 0.0 },
  disconnected:      { a: "#64748B", b: "#334155", glow: 0.25, speed: 0.06, amp: 0.02, pulse: 0.0,   rate: 0.2, orbit: 0.04, spread: 0.0 },
};
