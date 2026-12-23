// View preferences. Changes apply at once and hold no user content.
import { useEffect, useRef } from "react";
import { motion } from "motion/react";
import { providerName, type Quality, type Settings } from "../app/settings.ts";
import { ModelPicker } from "./ModelPicker.tsx";
import type { GraphicsSupport } from "../core/webgl.ts";

const qualities: [Quality, string, string][] = [
  ["performance", "Performance", "15 fps while working, still when idle. Recommended alongside local models."],
  ["balanced", "Balanced", "Always moving, up to 60 fps. Up to a quarter of a CPU core more."],
  ["cinematic", "Cinematic", "60 fps with bloom. Up to half a CPU core more."],
];

interface Props {
  settings: Settings;
  choose(route: string): void;
  /** Use the hosted model for spoken questions too, or keep them local. */
  speakWith(cloud: boolean): void;
  update(change: Partial<Settings>): void;
  /** Quality in use, lower than chosen when frames were slow. */
  effective: Quality;
  graphics: GraphicsSupport;
  handsfree: boolean;
  canEnable: boolean;
  toggleHandsfree(on: boolean): void;
  onClose(): void;
}

export function SettingsSheet({ settings, choose, speakWith, update, effective, graphics, handsfree, canEnable, toggleHandsfree, onClose }: Props) {
  const first = useRef<HTMLButtonElement>(null);
  useEffect(() => { first.current?.focus(); }, []);
  const graphicsNote = graphics === "hardware" ? null
    : graphics === "software" ? "Only a software renderer is available, so the core is shown as a still image."
    : "WebGL is unavailable, so the core is shown as a still image.";
  return <motion.div className="sheet" role="dialog" aria-modal="true" aria-labelledby="settingsTitle"
    initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 12 }}
    transition={{ type: "spring", stiffness: 320, damping: 32 }}>
    <div className="sheetHead">
      <h2 id="settingsTitle">Settings</h2>
      <button ref={first} className="ghost" onClick={onClose} aria-label="Close settings">Close</button>
    </div>
    <fieldset>
      <legend>Answer model</legend>
      <ModelPicker route={settings.route} choose={choose}/>
    </fieldset>
    <fieldset>
      <legend>Voice</legend>
      {settings.route && settings.route !== "local" && <label className="option check">
        <input type="checkbox" aria-label="Hosted voice" checked={settings.voiceCloud}
          onChange={e => speakWith(e.target.checked)}/>
        <span><strong>Answer spoken questions with {providerName(settings.route)}</strong><small>Sends what you say
          after the prompt without review. Charges may apply. Off uses local Qwen.</small></span>
      </label>}
      <label className="option check">
        <input type="checkbox" aria-label="Hands-free" checked={handsfree} disabled={!handsfree && !canEnable}
          onChange={e => toggleHandsfree(e.target.checked)}/>
        <span><strong>Hands-free this session</strong><small>Listen for “Hey Jarvis” even in the tray.
          Wait for “Yes?” before asking. Nearby voices can request screen descriptions aloud.</small></span>
      </label>
      <label className="option check">
        <input type="checkbox" checked={settings.autoListen} onChange={e => update({ autoListen: e.target.checked })}/>
        <span><strong>Start hands-free on launch</strong><small>Open the microphone each time JARVIS starts.
          Mute ends the current session only.</small></span>
      </label>
    </fieldset>
    <fieldset>
      <legend>Graphics quality</legend>
      {qualities.map(([value, name, hint]) => <label key={value} className="option">
        <input type="radio" name="quality" value={value} checked={settings.quality === value}
          onChange={() => update({ quality: value })}/>
        <span><strong>{name}</strong><small>{hint}</small></span>
      </label>)}
      {effective !== settings.quality && <p className="note" role="status">
        Lowered to {effective} for this session because frames were slow.
      </p>}
      {graphicsNote && <p className="note">{graphicsNote}</p>}
    </fieldset>
    <fieldset>
      <legend>Motion</legend>
      <label className="option">
        <input type="radio" name="motion" checked={settings.motion === "system"} onChange={() => update({ motion: "system" })}/>
        <span><strong>Follow Windows</strong><small>Uses the Windows animation effects setting.</small></span>
      </label>
      <label className="option">
        <input type="radio" name="motion" checked={settings.motion === "reduce"} onChange={() => update({ motion: "reduce" })}/>
        <span><strong>Reduce motion</strong><small>Still core, no startup sequence, minimal transitions.</small></span>
      </label>
      <label className="option check">
        <input type="checkbox" checked={settings.startup} onChange={e => update({ startup: e.target.checked })}/>
        <span><strong>Play the startup sequence</strong></span>
      </label>
    </fieldset>
    <dl className="about">

      <dt>Version</dt><dd>JARVIS 1.0.0 · By Wilsoft Labs</dd>
      <dt>Elsewhere</dt><dd>Memory, history and connectors stay in the terminal tools.</dd>
    </dl>
  </motion.div>;
}
