import { useCallback, useEffect, useRef, useState } from "react";
import { escalatedIds, newEscalations, type Alert, type MapSnapshot, type CaseSummary, type SystemStatus } from "@garmahat/shared";
import { CITY, MODE, dashClient } from "./client";

export interface Async<T> { data: T | null; error: string | null }

/** Beep for escalations. Best effort: only ever called after the user switched sound on (a user gesture). */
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

export const POLL_MS = 10_000;

export function useSystemStatus(): Async<SystemStatus> {
  const [state, setState] = useState<Async<SystemStatus>>({ data: null, error: null });
  useEffect(() => {
    // The first call can run before sign-in finishes ("No federated jwt"): retry after 3 s while it fails, else every 60 s.
    let t: ReturnType<typeof setTimeout> | undefined;
    let alive = true;
    const load = () => dashClient.systemStatus(CITY).then(
      (data) => { if (!alive) return; setState({ data, error: null }); t = setTimeout(load, 60_000); },
      (e: unknown) => { if (!alive) return; setState((s) => ({ data: s.data, error: String(e) })); t = setTimeout(load, 3_000); },
    );
    void load();
    return () => { alive = false; clearTimeout(t); };
  }, []);
  return state;
}

/** Latest alerts (newest first) for the banner. The sound is driven by escalations seen in the snapshot, not here. */
export function useAlerts(): Alert[] {
  const [alerts, setAlerts] = useState<Alert[]>([]);
  useEffect(() => dashClient.onAlert(CITY, MODE, (a) => setAlerts((prev) => [a, ...prev].slice(0, 5))), []);
  return alerts;
}

/**
 * Map snapshot kept live by onCaseChange; re-fetched every 10 s while the push channel is down (polling fallback).
 * `onEscalation` fires once per case that becomes escalated after the first load.
 */
export function useSnapshot(onEscalation?: (ids: string[]) => void): Async<MapSnapshot> & { polling: boolean } {
  const [state, setState] = useState<Async<MapSnapshot>>({ data: null, error: null });
  const [connected, setConnected] = useState(true);
  const seen = useRef<Set<string> | null>(null);
  const cb = useRef(onEscalation);
  useEffect(() => { cb.current = onEscalation; });

  const observe = useCallback((cases: CaseSummary[]) => {
    const fresh = newEscalations(seen.current, cases);
    seen.current = escalatedIds(cases);
    if (fresh.length) cb.current?.(fresh);
  }, []);

  useEffect(() => {
    let live = true;
    const offs = dashClient.onCaseChange(CITY, MODE, (change) => {
      const summary = JSON.parse(change.summary) as CaseSummary;
      setState((s) => {
        if (!s.data) return s;
        const others = s.data.cases.filter((c) => c.id !== change.caseId);
        const cases = change.removed ? others : [...others, summary];
        queueMicrotask(() => observe(cases));
        return { ...s, data: { ...s.data, cases } };
      });
    });
    const offConn = dashClient.onConnection(setConnected);
    dashClient.mapSnapshot(CITY, MODE).then(
      (snap) => {
        if (!live) return;
        setState((s) => {
          const cases = s.data ? mergeNewer(snap.cases, s.data.cases) : snap.cases;
          queueMicrotask(() => observe(cases));
          return { data: { ...snap, cases }, error: null };
        });
      },
      (e: unknown) => live && setState((s) => ({ data: s.data, error: String(e) })),
    );
    return () => { live = false; offs(); offConn(); };
  }, [observe]);

  useEffect(() => {
    if (connected) return;
    let live = true;
    const t = setInterval(() => {
      dashClient.mapSnapshot(CITY, MODE).then(
        (snap) => { if (live) { setState({ data: snap, error: null }); observe(snap.cases); } },
        (e: unknown) => live && setState((s) => ({ data: s.data, error: String(e) })),
      );
    }, POLL_MS);
    return () => { live = false; clearInterval(t); };
  }, [connected, observe]);

  // Case changes arrive by subscription, shelter bed counts do not: refetch only the shelters
  // every POLL_MS while the page is visible (the full snapshot is polled above when push is down).
  useEffect(() => {
    if (!connected) return;
    let live = true;
    const t = setInterval(() => {
      if (document.visibilityState === "hidden") return;
      dashClient.shelters(CITY).then(
        (shelters) => { if (live) setState((s) => (s.data ? { ...s, data: { ...s.data, shelters } } : s)); },
        () => {}, // keep the last counts; the next tick retries
      );
    }, POLL_MS);
    return () => { live = false; clearInterval(t); };
  }, [connected]);

  return { ...state, polling: !connected };
}

// A change that arrived while the snapshot was loading is newer than the snapshot.
function mergeNewer(snap: CaseSummary[], live: CaseSummary[]): CaseSummary[] {
  const byId = new Map(snap.map((c) => [c.id, c]));
  live.forEach((c) => byId.set(c.id, c));
  return [...byId.values()];
}

/** Escalation sound is OFF until the user switches it on (a click also unlocks browser audio). Not persisted. */
export function useSound(): [boolean, () => void] {
  const [on, setOn] = useState(false);
  const toggle = useCallback(() => { if (!on) playEscalationSound(); setOn(!on); }, [on]);
  return [on, toggle];
}
