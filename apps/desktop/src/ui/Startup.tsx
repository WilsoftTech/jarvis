// Startup sequence. Every status line reflects a real host answer. Nothing waits on a timer
// beyond the entrance animation itself, and any key or click skips it.
import { useEffect, useState } from "react";
import { motion, useAnimate } from "motion/react";
import { stagger } from "motion";

export interface Check { name: string; value: string; tone: "ok" | "warn" | "pending" }

const backdrop = {
  shown: { opacity: 1 },
  gone: { opacity: 0, transition: { when: "afterChildren", duration: 0.35 } },
} as const;
const content = {
  shown: { opacity: 1, scale: 1 },
  gone: { opacity: 0, scale: 0.97, transition: { duration: 0.22 } },
} as const;

interface Props {
  checks: Check[];
  /** The first host poll has finished. */
  ready: boolean;
  onDone(): void;
}

export function Startup({ checks, ready, onDone }: Props) {
  const [scope, animate] = useAnimate<HTMLDivElement>();
  const [entered, setEntered] = useState(false);

  useEffect(() => {
    const controls = animate([
      [".spark", { scale: [0, 1], opacity: [0, 1] }, { duration: 0.35, at: 0.15 }],
      [".ring", { scale: [0.35, 1], opacity: [0, 1], rotate: [-120, 0] }, { duration: 0.65, at: 0.35 }],
      [".spark", { scale: [1, 0.55] }, { duration: 0.4, at: 0.55 }],
      [".wordmark", { opacity: [0, 1], letterSpacing: ["0.6em", "0.32em"] }, { duration: 0.5, at: 0.75 }],
      [".byline", { opacity: [0, 1] }, { duration: 0.35, at: 0.95 }],
      [".checks li", { opacity: [0, 1], x: [-6, 0] }, { duration: 0.25, delay: stagger(0.06), at: 1.05 }],
    ]);
    void controls.then(() => setEntered(true));
    return () => controls.stop();
  }, [animate]);

  useEffect(() => { if (entered && ready) onDone(); }, [entered, ready, onDone]);

  // On exit the content leaves first, then the black backdrop, so the two screens never overlap.
  return <motion.div className="startup" role="status" aria-label="JARVIS is starting"
    variants={backdrop} initial="shown" animate="shown" exit="gone" onClick={onDone}>
    <motion.div ref={scope} className="content" variants={content}>
    <div className="emblem" aria-hidden="true">
      <svg className="ring" viewBox="-100 -100 200 200">
        <g fill="none" stroke="var(--cyan)">
          <circle r="90" strokeDasharray="1 6" opacity=".5"/>
          <circle r="74" strokeDasharray="60 22 6 22" strokeWidth="1.5"/>
          <ellipse rx="86" ry="30" transform="rotate(-20)" opacity=".35"/>
          <ellipse rx="86" ry="30" transform="rotate(40)" opacity=".25"/>
        </g>
      </svg>
      <span className="spark"/>
    </div>
    <div className="wordmark">JARVIS</div>
    <div className="byline">By Wilsoft Labs</div>
    <ul className="checks">
      {checks.map(c => <li key={c.name} className={c.tone}>
        <span>{c.name}</span><span>{c.value}</span>
      </li>)}
    </ul>
    <div className="skip">Press any key to skip</div>
    </motion.div>
  </motion.div>;
}
