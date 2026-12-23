// The desktop assistant. Reviews, deadlines, voice turns, tasks and the stop belong to the Rust host;
// this view displays them and sends the operator's clicks. Behaviour matches Phases 08–17.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { AnimatePresence, MotionConfig, motion } from "motion/react";
import { CoreView } from "../core/CoreView.tsx";
import { graphicsSupport } from "../core/webgl.ts";
import { ModelPicker } from "../ui/ModelPicker.tsx";
import { SettingsSheet } from "../ui/SettingsSheet.tsx";
import { Startup, type Check } from "../ui/Startup.tsx";
import { TaskCenter } from "../ui/TaskCenter.tsx";
import { coreLabel, deriveCore } from "./coreState.ts";
import { choose, dictate, emptyDraft } from "./draft.ts";
import { useHost, useSettings, useSettledCore, useSystemReducedMotion } from "./hooks.ts";
import { greeting, lowerQuality, providerName, voiceRoute, type Quality, type Settings } from "./settings.ts";
import { guide, labels, mic, MODEL, voiceCue } from "./text.ts";

const fade = { initial: { opacity: 0, y: 8 }, animate: { opacity: 1, y: 0 }, exit: { opacity: 0, y: -6 },
  transition: { duration: 0.22, ease: [0.2, 0.8, 0.2, 1] } } as const;

export function App() {
  const [{ text: draft, pending }, setDraft] = useState(emptyDraft);
  const editor = useRef<HTMLInputElement>(null);
  function resolveDraft(useVoice: boolean) {
    setDraft(current => choose(current, useVoice));
    editor.current?.focus();
  }
  const [error, setError] = useState("");
  const [wake, setWake] = useState(false);
  const [waiting, setWaiting] = useState(false);
  const [armed, setArmed] = useState<number | null>(null);
  const [step, setStep] = useState<number | null>(null);
  const [stepArmed, setStepArmed] = useState(0);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [settings, update] = useSettings();
  const systemReduce = useSystemReducedMotion();
  const reduced = settings.motion === "reduce" || systemReduce;
  const [starting, setStarting] = useState(!!settings.route && settings.startup && !reduced);
  const [effective, setEffective] = useState<Quality>(settings.quality);
  const settingsButton = useRef<HTMLButtonElement>(null);

  const [host] = useHost({
    dictated: text => { setStep(null); setDraft(current => dictate(current, text)); },
    stopped: () => setDraft(emptyDraft),
    failed: () => setError("Desktop connection unavailable."),
    hid: () => { setStep(null); setDraft(emptyDraft); setError(""); setSettingsOpen(false); },
  });
  const { snapshot: [phase, id, text, reviewed = ""], hearing, task, connected, polled, hidden } = host;
  const route = settings.route === "local" ? "" : settings.route ?? "";
  const spoken = voiceRoute(settings);
  const [stage, voiceSerial, heardKind, heardText, speakReplies, level, preview, handsfree = false, answering = ""] = hearing;
  const [taskStage, taskSerial, taskSteps, reviewing, outcome] = task;
  const tasking = taskStage !== "off" || taskSteps.length > 0 || outcome !== "";
  const tip = step !== null && phase === "ready" && !tasking ? guide[step] : null;

  const derived = deriveCore({
    connected, phase, stage, taskStage, reviewing, outcome, stepStatuses: taskSteps.map(([, s]) => s),
  });
  const coreState = useSettledCore(derived);

  useEffect(() => { setEffective(settings.quality); }, [settings.quality]);
  useEffect(() => { if (phase !== "ready") setStep(null); }, [phase]);
  useEffect(() => { if (connected) setError(e => e === "Desktop connection unavailable." ? "" : e); }, [connected]);

  const endStartup = useCallback(() => setStarting(false), []);

  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (starting) { endStartup(); return; }
      if (e.key !== "Escape") return;
      if (settingsOpen) { setSettingsOpen(false); settingsButton.current?.focus(); }
      else if (handsfree) void invoke("mute");
      else if (step !== null) setStep(null);
      else { setDraft(emptyDraft); void invoke("dismiss"); }
    }
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [step, starting, settingsOpen, endStartup, handsfree]);

  useEffect(() => {
    setArmed(null);
    if (phase !== "review") return;
    // A double click on Review must not approve the next screen.
    const timer = window.setTimeout(() => setArmed(id), 700);
    return () => window.clearTimeout(timer);
  }, [phase, id]);

  useEffect(() => {
    setStepArmed(0);
    if (!reviewing) return;
    // Each step must be read before it can be approved, even after a quick double click.
    const timer = window.setTimeout(() => setStepArmed(reviewing), 700);
    return () => window.clearTimeout(timer);
  }, [reviewing, taskSerial]);

  async function act(command: string, args?: Record<string, unknown>) {
    setError(""); setWaiting(true);
    try {
      const result = await invoke(command, args);
      if (result === false) setError(command === "act"
        ? "JARVIS cannot start a task now. Use one line of up to 512 bytes."
        : command === "step" ? "That step is no longer waiting for you." : "Use one line of up to 1,024 UTF-8 bytes.");
      else setDraft(emptyDraft);
    } catch { setError("Request failed. Check the desktop connection."); }
    finally { setWaiting(false); }
  }
  async function talk() {
    setError("");
    try { if (!await invoke<boolean>("listen", spoken ? { wake, route: spoken } : { wake })) setError("The microphone is unavailable right now."); }
    catch { setError("Request failed. Check the desktop connection."); }
  }
  async function toggleHandsfree(on: boolean) {
    if (settingsOpen) closeSettings();
    setStep(null);
    setError("");
    try {
      if (!on) await invoke("mute");
      else if (!await invoke<boolean>("handsfree", spoken ? { route: spoken } : undefined)) setError("Hands-free could not start. Finish the current turn and try again.");
    } catch { setError("Request failed. Check the desktop connection."); }
  }
  function closeSettings() { setSettingsOpen(false); settingsButton.current?.focus(); }

  const canAsk = (phase === "ready" || phase === "answer" || phase === "failed") && !tasking;
  const live = stage !== "off";
  const choosing = canAsk && pending !== null;
  const canEnable = canAsk && !choosing && !live && connected && polled && !waiting;
  // Consume the launch choice even on failure. Later polls must never undo a mute.
  const launchPending = useRef(settings.autoListen);
  useEffect(() => {
    if (!settings.route || !polled || starting || !launchPending.current) return;
    launchPending.current = false;
    if (canEnable && !hidden && phase === "ready" && voiceSerial === 0 && !draft && !settingsOpen) {
      void toggleHandsfree(true);
    }
  }, [polled, starting, canEnable, hidden, phase, voiceSerial, draft, settingsOpen, settings.route]);
  // A running voice worker keeps the model it started with. Changing the model ends that session
  // and starts one new session, unless something else intervened.
  const restart = useRef(false);
  function chooseModel(change: Partial<Settings>) {
    update(change);
    if (handsfree && voiceRoute({ ...settings, ...change }) !== answering) {
      restart.current = true;
      void toggleHandsfree(false);
    }
  }
  useEffect(() => {
    if (!restart.current || live) return;
    restart.current = false;
    if (canEnable && !hidden) void toggleHandsfree(true);
  }, [live, canEnable, hidden]);
  const canSend = connected && !waiting && !live && !choosing && !!draft.trim();
  const cue = connected && canAsk ? voiceCue[stage] : undefined;
  const micOn = stage === "opening" || stage === "wake" || stage === "listening";
  const graphics = graphicsSupport();
  const compact = choosing || !!tip || tasking || !!text || phase === "review" || !!error || !!heardText;
  const view = tip ? "tour" : tasking ? "task" : "home";

  const checks: Check[] = useMemo(() => [
    { name: "Desktop host", value: !polled ? "Connecting…" : connected ? "Connected" : "Unavailable",
      tone: !polled ? "pending" : connected ? "ok" : "warn" },
    // Without an answer from the host, nothing is known about the stop or the data.
    { name: "Emergency stop", value: !polled ? "…" : !connected ? "Unknown" : phase === "stopped" ? "Latched" : "Clear",
      tone: !polled ? "pending" : !connected || phase === "stopped" ? "warn" : "ok" },
    { name: "Local data", value: !polled ? "…" : !connected ? "Unknown" : phase === "unavailable" ? "Unavailable" : "Ready",
      tone: !polled ? "pending" : !connected || phase === "unavailable" ? "warn" : "ok" },
    { name: "Voice at launch", value: settings.autoListen ? "Hands-free requested" : "Manual", tone: "ok" },
    { name: "Intelligence core", value: graphics === "hardware" ? "Real-time" : "Still image",
      tone: graphics === "hardware" ? "ok" : "warn" },
  ], [polled, connected, phase, graphics, settings.autoListen]);

  if (!settings.route && phase === "ready" && !live && !tasking) {
    return <main className="welcome">
      <header onMouseDown={e => { if (!(e.target as Element).closest("button")) void invoke("drag"); }}>
        <strong>JARVIS</strong><span>WILSOFT LABS</span>
        <button className="dismiss" aria-label="Dismiss to tray" onClick={() => void invoke("dismiss")}>×</button>
      </header>
      <div className="onboarding">
        <h1>Choose your model</h1>
        <p>For typed and spoken questions. Change anytime in Settings.</p>
        <ModelPicker key={String(hidden)} route={null} choose={route => update({ route, voiceCloud: route !== "local" })}/>
      </div>
    </main>;
  }
  // Screen questions and app tasks always use the local model, whatever answers questions.
  const current = tasking || stage === "looking" ? "" : live ? answering
    : ["review", "running"].includes(phase) ? reviewed : route;
  return <MotionConfig reducedMotion={reduced ? "always" : "user"}>
  <main data-guide={tip?.anchor} data-core={coreState} data-reduced={reduced}>
    <header onMouseDown={e => { if (e.button === 0 && !(e.target as Element).closest("button")) void invoke("drag"); }}>
      <strong>JARVIS</strong><span>WILSOFT LABS</span>
      {phase === "ready" && !tasking && !choosing && !live && <button className="guideToggle" aria-pressed={!!tip}
        onClick={() => setStep(tip ? null : 0)}>{tip ? "End guide" : "Guide"}</button>}
      <button ref={settingsButton} className="iconButton settingsButton" title="Settings" aria-label="Settings"
        aria-expanded={settingsOpen} onClick={() => setSettingsOpen(o => !o)}>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h10M18 7h2M4 17h4M12 17h8"/><circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/></svg>
      </button>
      <button className="dismiss" title="Dismiss to tray" aria-label="Dismiss to tray" onClick={() => act("dismiss")}>×</button>
    </header>
    <section className={phase} data-compact={compact}>
      <CoreView state={coreState} quality={effective} reducedMotion={reduced}
        paused={hidden || starting || settingsOpen} onSlow={() => setEffective(q => lowerQuality(q))}/>
      <div className="status" role="status" aria-live="polite">
        <span className="dot" aria-hidden="true"/>{cue && stage === "opening" ? "Preparing" : coreLabel[coreState]}
        <span className="model" title={current || MODEL}>{current ? "API · " + providerName(current) : "Local · " + MODEL}</span>
      </div>
      <AnimatePresence mode="popLayout" initial={false}>
        {choosing ? <div key="dictation" className="home" aria-live="polite" aria-atomic="true">
          <h1>Replace your draft?</h1>
          <p>Choosing a draft only updates the text box.</p>
          <article tabIndex={0} aria-label="Dictated text">{pending}</article>
        </div> : cue ? <div key="voice" className="home" aria-live="polite" aria-atomic="true">
          <h1>{cue[0]}</h1><p>{handsfree && stage === "wake" ? "Wait for “Yes?” before asking your question." : cue[1]}</p>
          {(stage === "listening" || stage === "wake") && level != null &&
            <meter aria-label="Microphone level" min={0} max={100} value={level}/>}
          {handsfree && stage === "wake" && <div className="examples">
            <div><span>Ask</span>What time is it?</div>
            <div><span>See</span>Look at my screen</div>
            <div><span>Do</span>Open Notepad and type hello</div>
            <small>Use registered apps. Click to approve each step.</small>
          </div>}
        </div> : view === "tour" && tip && step !== null ? <motion.div key="tour" className="tour" aria-live="polite" {...fade}>
          <div className="tag">QUICK GUIDE · {step + 1} / {guide.length}</div>
          <h1>{tip.title}</h1><p>{tip.hint}</p>
          <div className="tourNav">
            <button disabled={step === 0} onClick={() => setStep(step - 1)}>Back</button>
            <button className="primary" onClick={() => setStep(step + 1 === guide.length ? null : step + 1)}>
              {step + 1 === guide.length ? "Done" : "Next →"}
            </button>
          </div>
        </motion.div> : view === "task" ? <motion.div key="task" className="taskWrap" {...fade}>
          <TaskCenter task={task}/>
        </motion.div> : <motion.div key={`home-${phase}`} className="home" {...fade}>
          <h1>{phase === "ready" ? `${greeting(new Date().getHours())}.` : phase === "answer" && reviewed ? providerName(reviewed) + " response" : labels[phase]}</h1>
          {text && <article tabIndex={0}>{text}</article>}
          {phase === "ready" && connected && <p>{labels.ready} Ask by voice or type below.</p>}
          {phase === "failed" && <p>{reviewed ? "Request failed or expired. Check the API key, model and quota. Use local Qwen for screen requests." : "Review expired or local inference failed. Check the backend extra and Ollama."}</p>}
          {phase === "unavailable" && <p>This installation could not prepare its data, which may come from a newer release. Run the release status command from the deployment guide, then reinstall or restore a backup.</p>}
          {phase === "stopped" && <p>Requests are locked. Run python -m apps.backend.emergency clear, then exit from the tray and reopen.</p>}
          {phase === "review" && <p>{reviewed ? <>Send this text to <strong>{providerName(reviewed)}</strong> via {reviewed}{reviewed.startsWith("openrouter/") && " and its model host"}? Charges may apply. Expires in 30 seconds.</> : <>One question to {MODEL} on this PC. Approval expires in 30 seconds.</>}</p>}
          {phase === "running" && <p>Waiting for {reviewed ? providerName(reviewed) : MODEL + " on this PC"}.</p>}
          {!connected && <p>The desktop host is not answering. Nothing is running from this panel.</p>}
        </motion.div>}
      </AnimatePresence>
    </section>
    <AnimatePresence>
      {error && <motion.div key="error" className="toast error" role="alert"
        initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}>{error}</motion.div>}
    </AnimatePresence>
    {canAsk && !live && (heardKind === "reply" || heardKind === "notice") &&
      <div aria-live="polite" className="heard">
        {connected && !hidden && canAsk && preview && <div className="preview">Heard “{preview}”</div>}
        {heardKind === "reply" ? "JARVIS said: " : ""}{heardText}</div>}
    {phase === "ready" && canEnable && !tip && !heardText && !error && <button className="wakeCard"
      onClick={() => {
        if (!settings.autoListen) update({ autoListen: true });
        void toggleHandsfree(true);
      }}>
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 10v4m4-8v12m5-16v20m5-16v12m4-8v4"/></svg>
      <span><strong>{settings.autoListen ? "Resume “Hey Jarvis”" : "Enable “Hey Jarvis”"}</strong>
        <small>Listen now, in the tray and on future launches.<br/>Nearby voices can ask about your screen.</small></span>
    </button>}
    {canAsk && !handsfree && <form onSubmit={e => { e.preventDefault(); if (canSend) void act("propose", route ? { question: draft, route } : { question: draft }); }}>
      <input ref={editor} aria-label="Ask JARVIS" placeholder={route ? "Ask " + providerName(route) + "…" : "Ask JARVIS…"} spellCheck={false} autoComplete="off" maxLength={1024}
        value={draft} onChange={e => { const text = e.target.value; setDraft(current => ({ ...current, text })); }}/>
      <button hidden={live} className="primary" disabled={!canSend}>Review ↗</button>
      <button hidden={live} type="button" className="doIt" title="Plan steps in registered apps" disabled={!canSend}
        onClick={() => void act("act", { request: draft })}>Do</button>
    </form>}
    {choosing && <div className="actions" role="group" aria-label="Choose draft">
      <button onClick={() => resolveDraft(false)}>Keep draft</button>
      <button onClick={() => resolveDraft(true)}>Use dictation</button>
    </div>}
    {reviewing > 0 && <div className="actions">
      <button disabled={waiting} onClick={() => act("step", { index: reviewing, approve: false })}>Stop task</button>
      <button className="primary approve" data-armed={stepArmed === reviewing} disabled={waiting || stepArmed !== reviewing}
        onClick={() => act("step", { index: reviewing, approve: true })}>Approve step {reviewing}</button>
    </div>}
    {tasking && !reviewing && taskStage !== "off" && <button className="wide" onClick={() => void invoke("end_task")}>Stop task</button>}
    {tasking && taskStage === "off" && <button className="primary wide" onClick={() => void invoke("end_task")}>Done</button>}
    {handsfree && <div className="handsfree" role="status">Hands-free on · Stays on in the tray
      <small>{route && !answering ? "Voice uses local Qwen · Change in Settings" : settings.autoListen ? "Starts on launch · Change in Settings" : "This session only"}</small></div>}
    {canAsk && !choosing && !handsfree && <div className="voiceOptions">
      <label className="speakToggle"><input type="checkbox" checked={wake} disabled={live}
        onChange={e => setWake(e.target.checked)}/> Require “Hey Jarvis”</label>
      <label className="speakToggle"><input type="checkbox" checked={speakReplies} disabled={live}
      onChange={e => void invoke("speak_replies", { on: e.target.checked })}/> Read typed replies</label>
    </div>}
    {phase === "review" && <div className="actions">
      <button disabled={waiting} onClick={() => act("decide", { id, approve: false })}>Deny</button>
      <button className="primary approve" data-armed={armed === id} disabled={waiting || armed !== id}
        onClick={() => act("decide", { id, approve: true, route: reviewed })}>{reviewed ? "Send once" : "Approve once"}</button>
    </div>}
    {phase === "running" && <button className="wide" onClick={() => act("clear")}>Cancel request</button>}
    <footer>
      <div className="voice">
        {live ? <button className="mic live" disabled={stage === "closing"} onClick={() => void invoke("mute")}>■ Mute</button>
          : <button className="mic" disabled={!canAsk || choosing || waiting || !connected} onClick={() => void talk()}>🎙 Talk</button>}
        <span className={micOn ? "micOn" : ""} aria-live="polite">● {mic[stage]}</span>
      </div>
      <button className="stop" disabled={phase === "stopped"} onClick={() => act("stop")}>■ &nbsp; Emergency stop</button>
    </footer>
    <AnimatePresence>
      {settingsOpen && <SettingsSheet key="settings" settings={settings} update={update} choose={route => { chooseModel({ route, voiceCloud: route !== "local" }); closeSettings(); }}
        speakWith={voiceCloud => chooseModel({ voiceCloud })} effective={effective}
        handsfree={handsfree} canEnable={canEnable}
        toggleHandsfree={toggleHandsfree} graphics={graphics} onClose={closeSettings}/>}
    </AnimatePresence>
    <AnimatePresence>
      {starting && <Startup key="startup" checks={checks} ready={polled} onDone={endStartup}/>}
    </AnimatePresence>
  </main>
  </MotionConfig>;
}
