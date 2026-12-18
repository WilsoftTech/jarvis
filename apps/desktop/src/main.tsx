import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { invoke } from "@tauri-apps/api/core";

type Phase = "ready" | "review" | "running" | "answer" | "failed" | "stopped";
type Snapshot = [Phase, number, string];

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
  answer:"Local response", failed:"Request unavailable", stopped:"Emergency stop active"
};

function Assistant(){
  const [[phase,id,text],setSnapshot]=useState<Snapshot>(["ready",0,""]);
  const [draft,setDraft]=useState("");
  const [error,setError]=useState("");
  const [waiting,setWaiting]=useState(false);
  const [armed,setArmed]=useState<number|null>(null);

  useEffect(()=>{
    setArmed(null);
    if(phase!=="review") return;
    // A double click on Review must not approve the next screen.
    const timer=window.setTimeout(()=>setArmed(id),700);
    return ()=>window.clearTimeout(timer);
  },[phase,id]);

  useEffect(()=>{
    let alive=true, timer:number;
    async function poll(){
      try{
        const state=await invoke<Snapshot>("snapshot");
        if(alive){
          setSnapshot(prev=>prev.every((v,i)=>v===state[i]) ? prev : state);
          if(state[0]==="stopped") setDraft("");
        }
      }catch{if(alive)setError("Desktop connection unavailable.");}
      if(alive)timer=window.setTimeout(poll,200);
    }
    function hide(){ if(document.hidden){ setDraft(""); setError(""); setSnapshot(["ready",0,""]); } }
    function key(e:KeyboardEvent){ if(e.key==="Escape"){setDraft(""); void invoke("dismiss");} }
    void poll();
    document.addEventListener("visibilitychange",hide);
    window.addEventListener("keydown",key);
    return ()=>{alive=false;clearTimeout(timer);document.removeEventListener("visibilitychange",hide);window.removeEventListener("keydown",key);};
  },[]);

  async function act(command:string,args?:Record<string,unknown>){
    setError("");setWaiting(true);
    try{
      const result=await invoke(command,args);
      if(result===false) setError("Use one line of up to 1,024 UTF-8 bytes.");
      else setDraft("");
    }catch{ setError("Request failed. Check the desktop connection."); }
    finally{setWaiting(false);}
  }
  const canAsk=phase==="ready"||phase==="answer"||phase==="failed";
  return <main>
    <header onMouseDown={e=>{if(e.button===0 && !(e.target as Element).closest("button"))void invoke("drag");}}>
      <strong>JARVIS</strong><span>WILSOFT LABS</span>
      <button title="Dismiss to tray (Esc)" aria-label="Dismiss to tray" onClick={()=>act("dismiss")}>×</button>
    </header>
    <section className={phase}>
      <Signal busy={phase==="running"}/>
      <div className="tag"><i/> LOCAL ASSISTANT</div>
      <h1>{labels[phase]}</h1>
      {text && <article tabIndex={0}>{text}</article>}
      {phase==="ready" && <p>Ask a question on this PC. You’ll review it before it goes to Qwen.</p>}
      {phase==="failed" && <p>Review expired or local inference failed. Check the backend extra and Ollama.</p>}
      {phase==="stopped" && <p>Requests are locked. Exit from the tray and reopen JARVIS to resume.</p>}
      {phase==="review" && <p>One question to Qwen3 1.7B on this PC. Approval expires in 30 seconds.</p>}
      {phase==="running" && <p>Waiting for Qwen3 1.7B on this PC.</p>}
    </section>
    <div aria-live="polite" className="error">{error}</div>
    {canAsk && <form onSubmit={e=>{e.preventDefault(); if(!waiting && draft.trim())void act("propose",{question:draft});}}>
      <input aria-label="Ask JARVIS" placeholder="Ask JARVIS…" spellCheck={false} autoComplete="off" maxLength={1024} value={draft} onChange={e=>setDraft(e.target.value)}/>
      <button className="primary" disabled={waiting||!draft.trim()}>Review ↗</button>
    </form>}
    {phase==="review" && <div className="actions">
      <button disabled={waiting} onClick={()=>act("decide",{id,approve:false})}>Deny</button>
      <button className="primary" disabled={waiting||armed!==id} onClick={()=>act("decide",{id,approve:true})}>Approve once</button>
    </div>}
    {phase==="running" && <button onClick={()=>act("clear")}>Cancel request</button>}
    <footer><span>● &nbsp; Mic off</span><button disabled={phase==="stopped"} onClick={()=>act("stop")}>■ &nbsp; Emergency stop</button></footer>
  </main>;
}
createRoot(document.getElementById("root")!).render(<Assistant/>);
