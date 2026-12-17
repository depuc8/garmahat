import { useCallback, useEffect, useRef, useState } from "react";
import type { Alert, CaseSummary, MapSnapshot, SystemStatus } from "@garmahat/shared";
import { CITY, MODE, dashClient } from "./client";

export interface Async<T> { data: T | null; error: string | null }

/** Beep for escalations. Best effort: browsers may block audio before the first user gesture. */
export function playEscalationSound(): void {
  try {
    const Ctx = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!Ctx) return;
    const ctx = new Ctx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "square";
    osc.frequency.value = 880;
    gain.gain.value = 0.05;
    osc.connect(gain).connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.4);
    osc.onended = () => void ctx.close();
  } catch {
    // no audio available
  }
}

export function useSystemStatus(): Async<SystemStatus> {
  const [state, setState] = useState<Async<SystemStatus>>({ data: null, error: null });
  useEffect(() => {
    dashClient.systemStatus(CITY).then((data) => setState({ data, error: null }), (e: unknown) => setState({ data: null, error: String(e) }));
  }, []);
  return state;
}

/** Latest alerts (newest first). Plays the escalation sound for alerts with sound=true unless muted. */
export function useAlerts(muted: boolean): Alert[] {
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const mutedRef = useRef(muted);
  useEffect(() => { mutedRef.current = muted; });
  useEffect(() => dashClient.onAlert(CITY, MODE, (a) => {
    setAlerts((prev) => [a, ...prev].slice(0, 5));
    if (a.sound && !mutedRef.current) playEscalationSound();
  }), []);
  return alerts;
}

/** Map snapshot kept live by onCaseChange. A removed case leaves the list. */
export function useSnapshot(): Async<MapSnapshot> {
  const [state, setState] = useState<Async<MapSnapshot>>({ data: null, error: null });
  useEffect(() => {
    let live = true;
    const offs = dashClient.onCaseChange(CITY, MODE, (change) => {
      const summary = JSON.parse(change.summary) as CaseSummary;
      setState((s) => {
        if (!s.data) return s;
        const others = s.data.cases.filter((c) => c.id !== change.caseId);
        return { ...s, data: { ...s.data, cases: change.removed ? others : [...others, summary] } };
      });
    });
    dashClient.mapSnapshot(CITY, MODE).then(
      (snap) => live && setState((s) => ({ data: s.data ? { ...snap, cases: mergeNewer(snap.cases, s.data.cases) } : snap, error: null })),
      (e: unknown) => live && setState({ data: null, error: String(e) }),
    );
    return () => { live = false; offs(); };
  }, []);
  return state;
}

// A change that arrived while the snapshot was loading is newer than the snapshot.
function mergeNewer(snap: CaseSummary[], live: CaseSummary[]): CaseSummary[] {
  const byId = new Map(snap.map((c) => [c.id, c]));
  live.forEach((c) => byId.set(c.id, c));
  return [...byId.values()];
}

export function useMuted(): [boolean, () => void] {
  const [muted, setMuted] = useState(() => localStorage.getItem("gm-muted") === "1");
  const toggle = useCallback(() => setMuted((m) => { localStorage.setItem("gm-muted", m ? "0" : "1"); return !m; }), []);
  return [muted, toggle];
}
