// Host polling and view preferences. The polling contract is unchanged from Phases 08–17.
import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { Hearing, Snapshot, TaskSnapshot } from "./types.ts";
import { parseSettings, SETTINGS_KEY, type Settings } from "./settings.ts";
import { settle, SUCCESS_MS, type CoreState } from "./coreState.ts";

export interface HostState {
  snapshot: Snapshot;
  hearing: Hearing;
  task: TaskSnapshot;
  /** The last poll reached the host. */
  connected: boolean;
  /** At least one poll has finished, successfully or not. */
  polled: boolean;
  /** The panel is hidden. Rendering and transient view state stop. */
  hidden: boolean;
}

interface Handlers {
  /** A dictated question arrived. The local editor handles any draft conflict. */
  dictated(text: string): void;
  stopped(): void;
  failed(): void;
  /** The panel was hidden: clear the turn's view state. */
  hid(): void;
}

const same = <T extends readonly unknown[]>(a: T, b: T) => a.length === b.length && a.every((v, i) => v === b[i]);

export function useHost(handlers: Handlers): [HostState, (s: Snapshot) => void, (f: (h: Hearing) => Hearing) => void] {
  const [snapshot, setSnapshot] = useState<Snapshot>(["ready", 0, ""]);
  const [hearing, setHearing] = useState<Hearing>(["off", 0, "", "", false]);
  const [task, setTask] = useState<TaskSnapshot>(["off", 0, [], 0, ""]);
  const [connected, setConnected] = useState(true);
  const [polled, setPolled] = useState(false);
  const [hidden, setHidden] = useState(document.hidden);
  const applied = useRef(0);
  const on = useRef(handlers);
  on.current = handlers;

  useEffect(() => {
    let alive = true, timer: number;
    async function poll() {
      try {
        const state = await invoke<Snapshot>("snapshot");
        const heard = await invoke<Hearing>("voice");
        const doing = await invoke<TaskSnapshot>("task");
        if (alive) {
          setConnected(true);
          setTask(prev => JSON.stringify(prev) === JSON.stringify(doing) ? prev : doing);
          setSnapshot(prev => same(prev, state) ? prev : state);
          setHearing(prev => same(prev, heard) ? prev : heard);
          if (state[0] === "stopped") on.current.stopped();
          if (heard[2] === "question" && heard[1] !== applied.current) {
            applied.current = heard[1];
            if (!document.hidden && state[0] !== "stopped") on.current.dictated(heard[3]);
          }
        }
      } catch {
        if (alive) { setConnected(false); on.current.failed(); }
      }
      if (alive) { setPolled(true); timer = window.setTimeout(poll, 200); }
    }
    function visibility() {
      setHidden(document.hidden);
      if (!document.hidden) return;
      on.current.hid();
      setSnapshot(["ready", 0, ""]);
      setHearing(h => ["off", h[1], "", "", h[4]]);
    }
    void poll();
    document.addEventListener("visibilitychange", visibility);
    return () => { alive = false; clearTimeout(timer); document.removeEventListener("visibilitychange", visibility); };
  }, []);

  return [{ snapshot, hearing, task, connected, polled, hidden }, setSnapshot, setHearing];
}

function readSettings(): Settings {
  try { return parseSettings(localStorage.getItem(SETTINGS_KEY)); } catch { return parseSettings(null); }
}

export function useSettings(): [Settings, (change: Partial<Settings>) => void] {
  const [settings, set] = useState(readSettings);
  function update(change: Partial<Settings>) {
    set(prev => {
      const next = { ...prev, ...change };
      try { localStorage.setItem(SETTINGS_KEY, JSON.stringify(next)); } catch { /* preferences stay for this run */ }
      return next;
    });
  }
  return [settings, update];
}

export function useSystemReducedMotion(): boolean {
  const query = "(prefers-reduced-motion: reduce)";
  const [reduce, setReduce] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const list = window.matchMedia(query);
    const change = () => setReduce(list.matches);
    list.addEventListener("change", change);
    return () => list.removeEventListener("change", change);
  }, []);
  return reduce;
}

/** Shows success for SUCCESS_MS after the derived state becomes success, then idle. */
export function useSettledCore(state: CoreState): CoreState {
  const [expired, setExpired] = useState(false);
  useEffect(() => {
    setExpired(false);
    if (state !== "success") return;
    const timer = window.setTimeout(() => setExpired(true), SUCCESS_MS);
    return () => window.clearTimeout(timer);
  }, [state]);
  return settle(state, expired ? SUCCESS_MS : 0);
}
