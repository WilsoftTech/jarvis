// Static core for reduced motion, missing or software WebGL, and before the 3D scene loads.
import type { CoreState } from "../app/coreState.ts";

export function CoreFallback({ state }: { state: CoreState }) {
  return <svg aria-hidden="true" viewBox="-100 -100 200 200" className="coreFallback" data-state={state}>
    <defs>
      <radialGradient id="coreLight" cx="40%" cy="34%" r="70%">
        <stop offset="0" stopColor="var(--core-hi)"/>
        <stop offset=".35" stopColor="var(--core-a)"/>
        <stop offset=".8" stopColor="var(--core-b)" stopOpacity=".35"/>
        <stop offset="1" stopColor="var(--core-b)" stopOpacity="0"/>
      </radialGradient>
    </defs>
    <g fill="none" stroke="var(--core-a)">
      <circle r="88" strokeDasharray="1 6" opacity=".35"/>
      <ellipse rx="84" ry="30" transform="rotate(-18)" opacity=".28"/>
      <ellipse rx="78" ry="44" transform="rotate(36)" opacity=".22"/>
      <circle r="58" opacity=".4"/>
    </g>
    <circle r="56" fill="url(#coreLight)" opacity=".9"/>
  </svg>;
}
