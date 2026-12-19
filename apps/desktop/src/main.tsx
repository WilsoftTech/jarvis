import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { invoke } from "@tauri-apps/api/core";

type Phase = "ready" | "review" | "running" | "answer" | "failed" | "stopped" | "unavailable";
type Snapshot = [Phase, number, string];
type Stage = "off" | "opening" | "wake" | "listening" | "speaking" | "closing";
// Host-owned microphone state: stage, result serial, result kind, result text, speak replies.
type Hearing = [Stage, number, "" | "question" | "reply" | "notice", string, boolean];

// Host-owned app-control task: stage, serial, steps (text, status, note), step under review, outcome.
type TaskStage = "off" | "planning" | "running" | "closing";
type TaskSnapshot = [TaskStage, number, [string, string, string][], number, string];
const marks:Record<string,string> = {
  waiting:"○", review:"◆", running:"…", ok:"✓", failed:"✕", declined:"–", expired:"⌛", stopped:"■"
};

const mic:Record<Stage,string> = {
  off:"Mic off", opening:"Mic on · opening…", wake:"Mic on · say “Hey Jarvis”",
  listening:"Mic on · speak now", speaking:"Mic off · speaking", closing:"Closing mic…"
};

function Signal({ busy }: { busy: boolean }) {
  return <svg aria-hidden="true" viewBox="-100 -100 200 200" className={busy ? "signal busy" : "signal"}>
    <defs>
      <radialGradient id="light" cx="38%" cy="30%" r="70%">
        <stop stopColor="#edffff"/><stop offset=".28" stopColor="#72edff"/>
        <stop offset=".65" stopColor="#2079bf"/><stop offset="1" stopColor="#142e5c"/>
      </radialGradient>
    </defs>
    <g fill="none" stroke="#79e5ff">
      <circle r="89" strokeDasharray="1 6" opacity=".5"/>
      <circle r="78" opacity=".24"/>
      <circle r="78" strokeDasharray="78 65 20 82" strokeWidth="2"/>
      {[0,60,120].map(angle=><ellipse key={angle} transform={`rotate(${angle})`} rx="66" ry="39" opacity=".57"/>)}
      <circle r="31" strokeDasharray="4 3"/>
    </g>
    <circle r="24" fill="url(#light)"/><circle r="4" cx="78" fill="#aeffff"/>
  </svg>;
}

const labels:Record<Phase,string> = {
  ready:"How can I help?", review:"Send this question?", running:"Thinking locally…",
  answer:"Local response", failed:"Request unavailable", stopped:"Emergency stop active", unavailable:"Data unavailable"
};

const guide = [
  {anchor:"header", title:"Move the assistant", hint:"Drag the JARVIS title to place the panel anywhere on your displays."},
  {anchor:"question", title:"Review before sending", hint:"Type a question below. Review shows the exact text before you approve or deny it."},
  {anchor:"question", title:"Let JARVIS act", hint:"Do asks local Qwen for a short plan in apps you registered. You approve each step on its own, and the control is outlined on screen first."},
  {anchor:"mic", title:"Talk to JARVIS", hint:"Talk opens the microphone for one turn. Say “Hey Jarvis”, wait, then speak. Questions land in the box for you to review. Mute closes it at once."},
  {anchor:"stop", title:"Stop a request", hint:"Emergency stop cancels this request, stops every JARVIS window and stays on until you clear it from a terminal."},
  {anchor:"close", title:"Keep JARVIS nearby", hint:"Dismiss clears your turn and hides the panel. Click the tray icon to bring it back."},
] as const;

function Assistant(){
  const [[phase,id,text],setSnapshot]=useState<Snapshot>(["ready",0,""]);
  const [draft,setDraft]=useState("");
  const [error,setError]=useState("");
  const [waiting,setWaiting]=useState(false);
  const [armed,setArmed]=useState<number|null>(null);
  const [step,setStep]=useState<number|null>(null);
  const [hearing,setHearing]=useState<Hearing>(["off",0,"","",false]);
  const applied=useRef(0);
  const [task,setTask]=useState<TaskSnapshot>(["off",0,[],0,""]);
  const [taskStage,,taskSteps,reviewing,outcome]=task;
  const [stepArmed,setStepArmed]=useState(0);
  const [stage,,heardKind,heardText,speakReplies]=hearing;
  const tip=step!==null && phase==="ready" ? guide[step] : null;
  useEffect(()=>{ if(phase!=="ready")setStep(null); },[phase]);

  useEffect(()=>{
    function escape(e:KeyboardEvent){
      if(e.key!=="Escape")return;
      if(step!==null)setStep(null);
      else {setDraft("");void invoke("dismiss");}
    }
    window.addEventListener("keydown",escape);
    return ()=>window.removeEventListener("keydown",escape);
  },[step]);

  useEffect(()=>{
    setArmed(null);
    if(phase!=="review") return;
    // A double click on Review must not approve the next screen.
    const timer=window.setTimeout(()=>setArmed(id),700);
    return ()=>window.clearTimeout(timer);
  },[phase,id]);

  useEffect(()=>{
    setStepArmed(0);
    if(!reviewing) return;
    // Each step must be read before it can be approved, even after a quick double click.
    const timer=window.setTimeout(()=>setStepArmed(reviewing),700);
    return ()=>window.clearTimeout(timer);
  },[reviewing,task[1]]);

  useEffect(()=>{
    let alive=true, timer:number;
    async function poll(){
      try{
        const state=await invoke<Snapshot>("snapshot");
        const heard=await invoke<Hearing>("voice");
        const doing=await invoke<TaskSnapshot>("task");
        if(alive){
          setTask(prev=>JSON.stringify(prev)===JSON.stringify(doing) ? prev : doing);
          setSnapshot(prev=>prev.every((v,i)=>v===state[i]) ? prev : state);
          setHearing(prev=>prev.every((v,i)=>v===heard[i]) ? prev : heard);
          if(state[0]==="stopped") setDraft("");
          // A dictated question only fills the box. Review is still the operator's click.
          else if(heard[2]==="question" && heard[1]!==applied.current){
            applied.current=heard[1];
            setDraft(heard[3]);
          }
        }
      }catch{if(alive)setError("Desktop connection unavailable.");}
      if(alive)timer=window.setTimeout(poll,200);
    }
    function hide(){ if(document.hidden){ setStep(null); setDraft(""); setError(""); setSnapshot(["ready",0,""]); setHearing(h=>["off",h[1],"","",h[4]]); } }
    void poll();
    document.addEventListener("visibilitychange",hide);
    return ()=>{alive=false;clearTimeout(timer);document.removeEventListener("visibilitychange",hide);};
  },[]);

  async function act(command:string,args?:Record<string,unknown>){
    setError("");setWaiting(true);
    try{
      const result=await invoke(command,args);
      if(result===false) setError(command==="act"
        ? "JARVIS cannot start a task now. Use one line of up to 512 bytes."
        : command==="step" ? "That step is no longer waiting for you." : "Use one line of up to 1,024 UTF-8 bytes.");
      else setDraft("");
    }catch{ setError("Request failed. Check the desktop connection."); }
    finally{setWaiting(false);}
  }
  const tasking=taskStage!=="off"||taskSteps.length>0||outcome!=="";
  const canAsk=(phase==="ready"||phase==="answer"||phase==="failed")&&!tasking;
  const live=stage!=="off";
  const micOn=stage==="opening"||stage==="wake"||stage==="listening";
  async function talk(){
    setError("");
    try{ if(!await invoke<boolean>("listen")) setError("The microphone is unavailable right now."); }
    catch{ setError("Request failed. Check the desktop connection."); }
  }
  return <main data-guide={tip?.anchor}>
    <header onMouseDown={e=>{if(e.button===0 && !(e.target as Element).closest("button"))void invoke("drag");}}>
      <strong>JARVIS</strong><span>WILSOFT LABS</span>
      {phase==="ready" && <button className="guideToggle" aria-pressed={!!tip}
        onClick={()=>setStep(tip?null:0)}>{tip?"End guide":"Guide"}</button>}
      <button className="dismiss" title="Dismiss to tray" aria-label="Dismiss to tray" onClick={()=>act("dismiss")}>×</button>
    </header>
    <section className={phase}>
      <Signal busy={phase==="running"||taskStage==="planning"||taskStage==="running"}/>
      {tip && step!==null ? <div className="tour" aria-live="polite">
        <div className="tag">QUICK GUIDE · {step+1} / {guide.length}</div>
        <h1>{tip.title}</h1><p>{tip.hint}</p>
        <div className="tourNav">
          <button disabled={step===0} onClick={()=>setStep(step-1)}>Back</button>
          <button className="primary" onClick={()=>setStep(step+1===guide.length?null:step+1)}>
            {step+1===guide.length?"Done":"Next →"}
          </button>
        </div>
      </div> : tasking ? <div className="task" aria-live="polite">
        <div className="tag"><i/> STEP BY STEP</div>
        <h1>{taskStage==="planning" ? "Planning with local Qwen…" : taskStage==="off" ? "Task finished" : reviewing ? `Approve step ${reviewing}?` : "Working…"}</h1>
        <ol>{taskSteps.map(([label,status,note],i)=><li key={i} className={status}>
          <span className="mark">{marks[status]??"○"}</span><span>{label}{note && <small>{note}</small>}</span>
        </li>)}</ol>
        {reviewing>0 && <p>The control is outlined on screen. Approval runs this step only and expires in 30 seconds.</p>}
        {outcome && <p className="outcome">{outcome}</p>}
      </div> : <>
      <div className="tag"><i/> LOCAL ASSISTANT</div>
      <h1>{labels[phase]}</h1>
      {text && <article tabIndex={0}>{text}</article>}
      {phase==="ready" && <p>Ask a question on this PC. You’ll review it before it goes to Qwen.</p>}
      {phase==="failed" && <p>Review expired or local inference failed. Check the backend extra and Ollama.</p>}
      {phase==="unavailable" && <p>This installation could not prepare its data, which may come from a newer release. Run the release status command from the deployment guide, then reinstall or restore a backup.</p>}
      {phase==="stopped" && <p>Requests are locked. Run python -m apps.backend.emergency clear, then exit from the tray and reopen.</p>}
      {phase==="review" && <p>One question to Qwen3 1.7B on this PC. Approval expires in 30 seconds.</p>}
      {phase==="running" && <p>Waiting for Qwen3 1.7B on this PC.</p>}
      </>}
    </section>
    <div aria-live="polite" className="error">{error}</div>
    {!live && (heardKind==="reply"||heardKind==="notice") &&
      <div aria-live="polite" className="heard">{heardKind==="reply"?"JARVIS said: ":""}{heardText}</div>}
    {canAsk && <form onSubmit={e=>{e.preventDefault(); if(!waiting && draft.trim())void act("propose",{question:draft});}}>
      <input aria-label="Ask JARVIS" placeholder="Ask JARVIS…" spellCheck={false} autoComplete="off" maxLength={1024} value={draft} onChange={e=>setDraft(e.target.value)}/>
      <button className="primary" disabled={waiting||!draft.trim()}>Review ↗</button>
      <button type="button" className="doIt" title="Plan steps in registered apps" disabled={waiting||!draft.trim()}
        onClick={()=>void act("act",{request:draft})}>Do</button>
    </form>}
    {reviewing>0 && <div className="actions">
      <button disabled={waiting} onClick={()=>act("step",{index:reviewing,approve:false})}>Stop task</button>
      <button className="primary" disabled={waiting||stepArmed!==reviewing} onClick={()=>act("step",{index:reviewing,approve:true})}>Approve step {reviewing}</button>
    </div>}
    {tasking && !reviewing && taskStage!=="off" && <button onClick={()=>void invoke("end_task")}>Stop task</button>}
    {tasking && taskStage==="off" && <button className="primary" onClick={()=>void invoke("end_task")}>Done</button>}
    {canAsk && <label className="speakToggle"><input type="checkbox" checked={speakReplies}
      onChange={e=>void invoke("speak_replies",{on:e.target.checked})}/> Speak replies aloud</label>}
    {phase==="review" && <div className="actions">
      <button disabled={waiting} onClick={()=>act("decide",{id,approve:false})}>Deny</button>
      <button className="primary" disabled={waiting||armed!==id} onClick={()=>act("decide",{id,approve:true})}>Approve once</button>
    </div>}
    {phase==="running" && <button onClick={()=>act("clear")}>Cancel request</button>}
    <footer>
      <div className="voice">
        {live ? <button className="mic live" disabled={stage==="closing"} onClick={()=>void invoke("mute")}>■ Mute</button>
          : <button className="mic" disabled={!canAsk} onClick={()=>void talk()}>🎙 Talk</button>}
        <span className={micOn?"micOn":""} aria-live="polite">● {mic[stage]}</span>
      </div>
      <button className="stop" disabled={phase==="stopped"} onClick={()=>act("stop")}>■ &nbsp; Emergency stop</button>
    </footer>
  </main>;
}
createRoot(document.getElementById("root")!).render(<Assistant/>);
