// React host for the core. Chooses the 3D engine or the static fallback and owns its lifecycle.
import { useEffect, useRef, useState } from "react";
import type { CoreState } from "../app/coreState.ts";
import { PROFILES, type Quality } from "../app/settings.ts";
import type { CoreEngine } from "./engine.ts";
import { CoreFallback } from "./Fallback.tsx";
import { graphicsSupport } from "./webgl.ts";

interface Props {
  state: CoreState;
  quality: Quality;
  reducedMotion: boolean;
  /** The view is hidden or covered. Rendering stops. */
  paused: boolean;
  /** Frames kept missing their budget at this quality. */
  onSlow(): void;
}

export function CoreView({ state, quality, reducedMotion, paused, onSlow }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const engine = useRef<CoreEngine | null>(null);
  const [lost, setLost] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const slow = useRef(onSlow);
  slow.current = onSlow;
  const stateRef = useRef(state);
  stateRef.current = state;
  const realtime = !reducedMotion && !lost && graphicsSupport() === "hardware";

  useEffect(() => {
    if (!realtime || !canvas.current) return;
    let cancelled = false, made: CoreEngine | null = null, observer: ResizeObserver | null = null;
    const element = canvas.current;
    // The engine and Three.js load after first paint, in their own chunk.
    void import("./engine.ts").then(({ CoreEngine }) => {
      if (cancelled) return;
      try {
        made = new CoreEngine(element, PROFILES[quality], stateRef.current, {
          onSlow: () => slow.current(), onLost: () => setLost(true),
        });
      } catch { setLost(true); return; }
      engine.current = made;
      observer = new ResizeObserver(([entry]) => {
        const { width, height } = entry.contentRect;
        made?.resize(Math.round(width), Math.round(height));
      });
      observer.observe(element);
      setLoaded(true);
    }).catch(() => { if (!cancelled) setLost(true); });
    return () => {
      cancelled = true;
      observer?.disconnect();
      made?.dispose();
      engine.current = null;
      setLoaded(false);
    };
  }, [realtime, quality]);

  useEffect(() => { engine.current?.setState(state); }, [state, loaded]);

  useEffect(() => {
    const e = engine.current;
    if (!e) return;
    if (paused) e.stop(); else e.start();
  }, [paused, loaded]);

  return <div className="core" data-state={state} data-mode={realtime && loaded ? "realtime" : "static"}>
    {(!realtime || !loaded) && <CoreFallback state={state}/>}
    {/* A fresh canvas per engine: a disposed engine forces its context lost, so it cannot be reused. */}
    {realtime && <canvas key={quality} ref={canvas} aria-hidden="true"/>}
  </div>;
}
