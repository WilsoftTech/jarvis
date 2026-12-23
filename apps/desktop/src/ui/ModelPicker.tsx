import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { detectProvider, parseRoute, providers, type Provider } from "../app/settings.ts";
import { MODEL } from "../app/text.ts";

interface Props {
  route: string | null;
  choose(route: string): void;
}

const messages = {
  idle: "Paste a key to detect its provider.",
  manual: "Confirm the provider before checking this key.",
  saved: "Key saved on this PC",
  missing: "No saved key. Paste a key to begin.",
  malformed: "Check the key length and remove spaces.",
  checking: "Checking key and available models…",
  valid: "✓ Key verified",
  invalid: "Key rejected. It may be invalid or inactive.",
  denied: "Access denied. Check the key’s model permissions.",
  quota: "No available credit or key budget.",
  limited: "Rate limited. Try again later.",
  offline: "Couldn’t reach the provider. Try again.",
  unavailable: "No matching text model available.",
  error: "Couldn’t verify this key. Check the provider or try again.",
};
type Status = keyof typeof messages;
type Action = "check" | "status" | "save" | "use" | "remove";

async function credential(provider: Provider, action: Action, key = "", model = ""): Promise<{ status: Status; models: string[] }> {
  try {
    const result = await invoke<string>("credential", { provider, action, key, model });
    const [state, ...models] = result.split(/\r?\n/);
    if (action === "check" && state === "valid" && models.length &&
        models.every(id => parseRoute(provider + "/" + id))) {
      return { status: "valid" as const, models };
    }
    if (state !== "valid" && Object.hasOwn(messages, state)) {
      return { status: state as Status, models: [] };
    }
  } catch { /* Never surface IPC details, provider output or key material. */ }
  return { status: "error" as const, models: [] };
}

function CloudModel({ route, choose }: Props) {
  const [provider, setProvider] = useState<Provider>(() =>
    route && route !== "local" ? route.split("/")[0] as Provider : "openrouter");
  const [status, setStatus] = useState<Status>("idle");
  const [key, setKey] = useState("");
  const [saved, setSaved] = useState(false);
  const [remove, setRemove] = useState(false);
  const [models, setModels] = useState<string[]>([]);
  const [model, setModel] = useState("");
  const [busy, setBusy] = useState(false);
  const revision = useRef(0);

  useEffect(() => {
    if (key) return;
    const id = ++revision.current;
    void credential(provider, "status").then(result => {
      if (id !== revision.current) return;
      setSaved(result.status === "saved");
      setStatus(result.status);
    });
  }, [provider, key]);
  useEffect(() => () => { revision.current++; }, []);

  function reset() {
    revision.current++;
    setModels([]); setModel(""); setRemove(false); setSaved(false);
  }
  async function check(name: Provider, candidate: string) {
    const id = ++revision.current;
    setStatus("checking");
    const result = await credential(name, "check", candidate);
    if (revision.current !== id) return;
    setStatus(result.status);
    setModels(result.models);
    const previous = route?.startsWith(name + "/") ? route.slice(name.length + 1) : "";
    const preferred = [previous, providers[name][1]].find(id => result.models.includes(id));
    setModel(preferred ?? result.models[0] ?? "");
  }
  function edit(raw: string, pasted: boolean) {
    reset();
    const value = raw.trim();
    setKey(value);
    if (!value) { setStatus("idle"); return; }
    if (!/^[!-~]{8,2048}$/.test(value)) { setStatus("malformed"); return; }
    const detected = detectProvider(value);
    if (detected) setProvider(detected);
    if (pasted && detected) void check(detected, value);
    else setStatus("manual");
  }
  async function apply(action: "save" | "use" | "remove") {
    const id = ++revision.current;
    setBusy(true);
    const result = await credential(provider, action, key, model);
    if (revision.current !== id) return;
    setBusy(false); setRemove(false);
    if (action === "remove" && result.status === "missing") {
      reset(); setStatus("missing");
      if (route?.startsWith(provider + "/")) choose("local");
    } else if (action !== "remove" && result.status === "saved") {
      setKey(""); choose(provider + "/" + model);
    } else {
      setModels([]); setModel(""); setStatus(result.status);
    }
  }

  const verified = status === "valid";
  const rejected = ["invalid", "denied", "malformed"].includes(status);
  const name = providers[provider][0];
  return <div className="keyForm" data-state={verified ? "valid" : rejected ? "invalid" : status}>
    <label>API key<input type="password" autoComplete="off" spellCheck={false}
      placeholder={saved ? "Saved · Paste a replacement" : "Paste to detect and check"}
      value={key} disabled={busy} aria-invalid={rejected} aria-describedby="keyHelp keyResult"
      onPaste={e => { e.preventDefault(); edit(e.clipboardData.getData("text/plain"), true); }}
      onChange={e => edit(e.target.value, false)}/></label>
    <small id="keyHelp">Pasting a recognized key checks it with that provider. No prompt is sent.</small>
    <label>Provider<select aria-label="Provider" value={provider} disabled={busy}
      onChange={e => {
        const next = e.target.value as Provider;
        reset(); setProvider(next);
        if (detectProvider(key)) { setKey(""); setStatus("idle"); }
        else setStatus(key ? "manual" : "idle");
      }}>
      {Object.entries(providers).map(([id, [label]]) => <option key={id} value={id}>{label}</option>)}
    </select></label>
    <div id="keyResult" className="keyStatus" role="status">
      {busy ? "Updating…" : messages[status]}
      {saved && !key && <button disabled={busy} className="ghost" onClick={() => {
        if (!remove) setRemove(true);
        else void apply("remove");
      }}>{remove ? "Confirm removal" : "Remove key"}</button>}
    </div>
    {verified && <label>Model<select aria-label="Model" value={model} disabled={busy} onChange={e => setModel(e.target.value)}>
      {models.map(id => <option key={id} value={id}>{id}</option>)}
    </select></label>}
    <small>Typed questions go to {name}{provider === "openrouter" ? " and its model host" : ""} after you review them.
      Spoken questions go straight there, including from people nearby. Charges may apply.</small>
    {verified ? <button className="primary" disabled={busy || !model} onClick={() => void apply(key ? "save" : "use")}>
      {key ? "Save key and use model" : "Use model"}
    </button> : <button className="primary" disabled={busy || status === "checking" || (!saved && !key) ||
      (!!key && !/^[!-~]{8,2048}$/.test(key))} onClick={() => void check(provider, key)}>
      {status === "checking" ? "Checking…" : "Check with " + name}
    </button>}
  </div>;
}

export function ModelPicker({ route, choose }: Props) {
  const [cloud, setCloud] = useState(!!route && route !== "local");
  return <div className="modelPicker">
    <div className="modelModes" role="group" aria-label="Model source">
      <button aria-pressed={!cloud} onClick={() => setCloud(false)}>Local<small>Open weights</small></button>
      <button aria-pressed={cloud} onClick={() => setCloud(true)}>API<small>Open or closed</small></button>
    </div>
    {cloud ? <CloudModel route={route} choose={choose}/> : <>
      <div className="localModel"><strong>{MODEL}</strong>
        <small>Runs on this PC through Ollama. Requires the local model. No API key or external requests.</small></div>
      <button className="primary" onClick={() => choose("local")}>Use local Qwen</button>
    </>}
    <small>Screen questions and app tasks stay local.</small>
  </div>;
}
