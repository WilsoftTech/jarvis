import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { parseRoute, providers, type Provider } from "../app/settings.ts";
import { MODEL } from "../app/text.ts";

interface Props {
  route: string | null;
  choose(route: string): void;
}

type KeyState = "checking" | "saved" | "missing" | "error";

async function credential(provider: Provider, action: string, key = ""): Promise<KeyState> {
  try {
    const result = await invoke<string>("credential", { provider, action, key });
    if (result === "saved" || result === "missing") return result;
  } catch { /* Never display IPC details or the submitted key. */ }
  return "error";
}

function CloudModel({ provider, route, choose }: Props & { provider: Provider }) {
  const [model, setModel] = useState(route?.startsWith(provider + "/")
    ? route.slice(provider.length + 1) : String(providers[provider][1]));
  const [status, setStatus] = useState<KeyState>("checking");
  const [key, setKey] = useState("");
  const [remove, setRemove] = useState(false);
  const active = useRef(false);
  useEffect(() => {
    active.current = true;
    void credential(provider, "status").then(value => { if (active.current) setStatus(value); });
    return () => { active.current = false; };
  }, [provider]);
  const target = parseRoute(provider + "/" + model.trim());
  async function save() {
    if (!target) return;
    if (key.trim()) {
      setStatus("checking");
      const result = await credential(provider, "save", key.trim());
      setKey("");
      setStatus(result);
      if (!active.current || result !== "saved") return;
    } else if (status !== "saved") return;
    choose(target);
  }
  return <>
    <label>Model ID<input value={model} spellCheck={false} maxLength={128}
      onChange={e => setModel(e.target.value)}/></label>
    {!target && <p className="note">Use a model ID from this provider.</p>}
    <label>API key<input type="password" autoComplete="off" spellCheck={false}
      placeholder={status === "saved" ? "Saved · Enter a replacement" : "Paste your provider key"}
      value={key} maxLength={2048} onChange={e => setKey(e.target.value)}/></label>
    <div className="keyStatus" role="status">
      {status === "checking" ? "Checking Windows credentials…" : status === "error" ? "Key unavailable. Check the key and Windows credentials."
        : status === "saved" ? "Key saved on this PC" : "Save to Windows Credential Manager"}
      {status === "saved" && <button className="ghost" onClick={async () => {
        if (!remove) { setRemove(true); return; }
        setStatus("checking");
        const result = await credential(provider, "remove");
        setStatus(result); setRemove(false); setKey("");
        if (active.current && result === "missing" && route?.startsWith(provider + "/")) choose("local");
      }}>{remove ? "Confirm removal" : "Remove key"}</button>}
    </div>
    <small>Each approved text goes to {providers[provider][0]}{provider === "openrouter" ? " and its chosen model host" : ""}. Provider charges and data policies apply.</small>
    <button className="primary" disabled={!target || status === "checking" ||
      (key.trim() ? !/^[!-~]{8,2048}$/.test(key.trim()) : status !== "saved")} onClick={save}>
      {key.trim() ? "Save key and use model" : "Use model"}</button>
  </>;
}

export function ModelPicker({ route, choose }: Props) {
  const [cloud, setCloud] = useState(!!route && route !== "local");
  const [provider, setProvider] = useState<Provider>(() => route && route !== "local" ? route.split("/")[0] as Provider : "openrouter");
  return <div className="modelPicker">
    <div className="modelModes" role="group" aria-label="Model source">
      <button aria-pressed={!cloud} onClick={() => setCloud(false)}>Local<small>Open weights</small></button>
      <button aria-pressed={cloud} onClick={() => setCloud(true)}>API<small>Open or closed</small></button>
    </div>
    {cloud ? <>
      <label>Provider<select value={provider} onChange={e => setProvider(e.target.value as Provider)}>
        {Object.entries(providers).map(([id, [name]]) => <option key={id} value={id}>{name}</option>)}
      </select></label>
      <CloudModel key={provider} provider={provider} route={route} choose={choose}/>
    </> : <>
      <div className="localModel"><strong>{MODEL}</strong>
        <small>Runs on this PC through Ollama. Requires the local model. No API key or external requests.</small></div>
      <button className="primary" onClick={() => choose("local")}>Use local Qwen</button>
    </>}
    <small>Voice, screen and app tasks stay local.</small>
  </div>;
}
