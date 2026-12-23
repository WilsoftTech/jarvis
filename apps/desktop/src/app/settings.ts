// View preferences. Stored locally in the WebView profile. They hold no user content.

export type Quality = "performance" | "balanced" | "cinematic";
export type MotionPreference = "system" | "reduce";

export const providers = {
  openrouter: ["OpenRouter", "openrouter/free"],
  openai: ["OpenAI", "gpt-5-mini"],
  anthropic: ["Anthropic · Claude", "claude-haiku-4-5"],
  gemini: ["Google Gemini", "gemini-3.1-flash-lite"],
  deepseek: ["DeepSeek", "deepseek-flash"],
  xai: ["xAI · Grok", "grok-4.7"],
  mistral: ["Mistral", "mistral-small-latest"],
  groq: ["Groq", "llama-3.3-70b-versatile"],
} as const;
export type Provider = keyof typeof providers;

// Short or shared prefixes (especially sk-) never select a network destination.
export function detectProvider(key: string): Provider | null {
  if (!/^[!-~]{20,2048}$/.test(key)) return null;
  if (key.startsWith("sk-or-v1-")) return "openrouter";
  if (key.startsWith("sk-proj-") || key.startsWith("sk-svcacct-")) return "openai";
  if (key.startsWith("sk-ant-api")) return "anthropic";
  if (key.startsWith("AIza") || key.startsWith("AQ.")) return "gemini";
  if (key.startsWith("xai-")) return "xai";
  if (key.startsWith("gsk_")) return "groq";
  return null;
}

export function parseRoute(value: unknown): string | null {
  if (value === "local") return value;
  if (typeof value !== "string") return null;
  const [provider, ...parts] = value.split("/");
  if (!Object.hasOwn(providers, provider)) return null;
  const model = parts.join("/");
  if (/^(sk-|AIza|gsk_|xai-|AQ\.)/.test(model)) return null;
  const valid = ["openrouter", "groq"].includes(provider)
    ? /^[A-Za-z0-9][A-Za-z0-9._-]*(?:\/[A-Za-z0-9._-]+)?(?::[A-Za-z0-9_-]+)?$/
    : /^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$/;
  return model.length <= 128 && !model.includes("..") && valid.test(model) ? value : null;
}

export function providerName(route: string): string {
  return providers[route.split("/")[0] as Provider]?.[0] ?? "Local";
}

/** The hosted model for spoken questions, or an empty string for the local one. */
export function voiceRoute(settings: Pick<Settings, "route" | "voiceCloud">): string {
  return settings.voiceCloud && settings.route && settings.route !== "local" ? settings.route : "";
}

export interface Settings {
  route: string | null;
  /** Spoken questions may go to the hosted model without review. Never inferred from the route. */
  voiceCloud: boolean;
  quality: Quality;
  startup: boolean;
  autoListen: boolean;
  motion: MotionPreference;
}

export const SETTINGS_KEY = "jarvis.view.v1";
export const DEFAULT_SETTINGS: Settings = { route: null, voiceCloud: false, quality: "performance", startup: true, autoListen: false, motion: "system" };

const QUALITIES: readonly Quality[] = ["performance", "balanced", "cinematic"];

/** Accepts only known values. Anything else falls back to the default for that field. */
export function parseSettings(raw: string | null): Settings {
  let value: unknown = null;
  try { value = raw === null ? null : JSON.parse(raw); } catch { value = null; }
  const v = (typeof value === "object" && value !== null ? value : {}) as Record<string, unknown>;
  return {
    route: parseRoute(v.route),
    voiceCloud: v.voiceCloud === true,
    autoListen: v.autoListen === true,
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
  /**
   * Frame cap once a calm state has settled for SETTLE_MS. 0 holds the last frame until the state
   * changes. Each presented WebGL frame costs about 1 % of a core in WebView2 on the reference laptop.
   */
  restFps: number;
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
  performance: { fps: 15, calmFps: 15, restFps: 0, pixelRatio: 1, particles: 500, filaments: 4, detail: 20, bloom: false, antialias: false },
  balanced: { fps: 60, calmFps: 30, restFps: 30, pixelRatio: 1.5, particles: 1400, filaments: 7, detail: 36, bloom: false, antialias: true },
  cinematic: { fps: 60, calmFps: 60, restFps: 60, pixelRatio: 2, particles: 3200, filaments: 10, detail: 56, bloom: true, antialias: true },
};

/** A calm state animates at its calm cap this long before dropping to the rest cap. */
export const SETTLE_MS = 2500;

/** One step down, used when frames repeatedly miss their budget. */
export function lowerQuality(q: Quality): Quality {
  return q === "cinematic" ? "balanced" : "performance";
}

export function greeting(hour: number): string {
  if (hour >= 5 && hour < 12) return "Good morning";
  if (hour >= 12 && hour < 18) return "Good afternoon";
  return "Good evening";
}
