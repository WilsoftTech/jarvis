// Command centre for a Phase 17 app-control task. Display only: the host owns every step.
import { motion } from "motion/react";
import type { TaskSnapshot } from "../app/types.ts";
import { stepStatus } from "../app/text.ts";

export function TaskCenter({ task }: { task: TaskSnapshot }) {
  const [stage, , steps, reviewing, outcome] = task;
  const done = steps.filter(([, status]) => status === "ok").length;
  const title = stage === "planning" ? "Planning with local Qwen…"
    : stage === "off" ? "Task finished"
    : reviewing ? `Approve step ${reviewing}?` : "Working…";
  return <div className="task">
    <div className="tag"><i/> COMMAND CENTER · STEP BY STEP</div>
    <h1 aria-live="polite">{title}</h1>
    {steps.length > 0 && <div className="progress" aria-label={`${done} of ${steps.length} steps completed`}>
      <span>{done} / {steps.length} completed</span>
      <div className="bar"><motion.div className="fill" animate={{ scaleX: done / steps.length }}
        initial={false} transition={{ type: "spring", stiffness: 140, damping: 24 }}/></div>
    </div>}
    <ol>
      {steps.map(([label, status, note], i) => {
        const [mark, word] = stepStatus[status] ?? ["○", status];
        return <motion.li key={i} className={status} layout="position"
          initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: i * 0.03 }}
          aria-current={i + 1 === reviewing ? "step" : undefined}>
          <span className="mark" aria-hidden="true">{mark}</span>
          <span className="body">{label}{note && <small>{note}</small>}</span>
          <span className="word">{word}</span>
        </motion.li>;
      })}
    </ol>
    {reviewing > 0 && <p>The control is outlined on screen. Approval runs this step only and expires in 30 seconds.</p>}
    {outcome && <p className="outcome">{outcome}</p>}
  </div>;
}
