// View preferences. Stored locally in the WebView profile. They hold no user content.

export type Quality = "performance" | "balanced" | "cinematic";
export type MotionPreference = "system" | "reduce";

export interface Settings {
  quality: Quality;
  startup: boolean;
  motion: MotionPreference;
}

export const SETTINGS_KEY = "jarvis.view.v1";
export const DEFAULT_SETTINGS: Settings = { quality: "performance", startup: true, motion: "system" };

const QUALITIES: readonly Quality[] = ["performance", "balanced", "cinematic"];

/** Accepts only known values. Anything else falls back to the default for that field. */
export function parseSettings(raw: string | null): Settings {
  let value: unknown = null;
  try { value = raw === null ? null : JSON.parse(raw); } catch { value = null; }
  const v = (typeof value === "object" && value !== null ? value : {}) as Record<string, unknown>;
  return {
    quality: QUALITIES.includes(v.quality as Quality) ? v.quality as Quality : DEFAULT_SETTINGS.quality,
    startup: typeof v.startup === "boolean" ? v.startup : DEFAULT_SETTINGS.startup,
    motion: v.motion === "reduce" || v.motion === "system" ? v.motion : DEFAULT_SETTINGS.motion,
  };
}

export interface RenderProfile {
  /** Frame cap while the core is active. */
  fps: number;
  /** Frame cap in calm states (idle, awaiting approval, error, disconnected), where motion is slow. */
  calmFps: number;
  /** Upper bound for devicePixelRatio. */
  pixelRatio: number;
  particles: number;
  filaments: number;
  /** Icosphere subdivision of the shell. */
  detail: number;
  bloom: boolean;
  antialias: boolean;
}

export const PROFILES: Record<Quality, RenderProfile> = {
  performance: { fps: 30, calmFps: 15, pixelRatio: 1, particles: 500, filaments: 4, detail: 20, bloom: false, antialias: false },
  balanced: { fps: 60, calmFps: 30, pixelRatio: 1.5, particles: 1400, filaments: 7, detail: 36, bloom: false, antialias: true },
  cinematic: { fps: 60, calmFps: 60, pixelRatio: 2, particles: 3200, filaments: 10, detail: 56, bloom: true, antialias: true },
};

/** One step down, used when frames repeatedly miss their budget. */
export function lowerQuality(q: Quality): Quality {
  return q === "cinematic" ? "balanced" : "performance";
}

export function greeting(hour: number): string {
  if (hour >= 5 && hour < 12) return "Good morning";
  if (hour >= 12 && hour < 18) return "Good afternoon";
  return "Good evening";
}
