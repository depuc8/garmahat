import type { Alert, Case, CaseChange, CaseState, DashboardSubscribe, Mode, Volunteer } from "@garmahat/shared";
import { CITY_ID, SEED_CASES, VOLUNTEERS, summarize } from "./dashData";

const clone = <T,>(v: T): T => structuredClone(v);

let cases = new Map<string, Case>();
let version = 1;
let alertSeq = 0;
const caseListeners = new Set<(c: CaseChange) => void>();
const alertListeners = new Set<(a: Alert) => void>();

export function resetDash(): void {
  cases = new Map(SEED_CASES.map((c) => [c.id, clone(c)]));
  version = 1;
  alertSeq = 0;
}
resetDash();

export const allCases = (): Case[] => [...cases.values()];
export const getCase = (id: string): Case | undefined => cases.get(id);
export const findCase = (id?: string | null, shortRef?: string | null): Case | undefined =>
  id ? cases.get(id) : allCases().find((c) => c.shortRef === shortRef);
export const isOpen = (c: Case): boolean => !["RESOLVED", "MERGED", "CANCELLED"].includes(c.state);

export function allVolunteers(): Volunteer[] {
  const activeCases = allCases().filter(isOpen);
  return VOLUNTEERS.map((v) => {
    const activeCase = activeCases.find((c) => c.assignment?.volunteerId === v.id && !c.assignment.releasedAt);
    return activeCase ? { ...v, status: "BUSY", activeCaseId: activeCase.id } : v;
  });
}

export const dashSubscribe: DashboardSubscribe = {
  caseChanges(_cityId, _mode: Mode, cb) {
    caseListeners.add(cb);
    return () => void caseListeners.delete(cb);
  },
  alerts(_cityId, _mode: Mode, cb) {
    alertListeners.add(cb);
    return () => void alertListeners.delete(cb);
  },
};

function emitAlert(kind: Alert["kind"], c: Case, message: string, sound: boolean): void {
  const a: Alert = { cityId: CITY_ID, mode: "REAL", id: `alert-${++alertSeq}`, kind, caseId: c.id, message, at: new Date().toISOString(), sound };
  alertListeners.forEach((cb) => cb(a));
}

/** Move a case to a new state: updates the detail record and pushes onCaseChange (+ an alert on escalation). */
export function transition(id: string, to: CaseState, actor = "dispatcher", reason: string | null = null): void {
  const c = cases.get(id);
  if (!c) return;
  const from = c.state;
  c.state = to;
  c.timeline.items = [...c.timeline.items, { at: new Date().toISOString(), actor, action: `State ${from} → ${to}`, fromState: from, toState: to, reason, details: null }];
  if (to === "ASSIGNED" && !c.assignment) {
    const v = VOLUNTEERS.find((x) => x.name === actor);
    c.assignment = {
      volunteerId: v?.id ?? "vol-neha", volunteerName: actor, claimedAt: new Date().toISOString(), etaS: 420,
      reachedAt: null, releasedAt: null, releaseReason: null, recommendedShelterId: "shelter-gandhi",
    };
  }
  if (to === "ON_SITE" && c.assignment) c.assignment.reachedAt = new Date().toISOString();
  const change: CaseChange = {
    cityId: CITY_ID, mode: "REAL", caseId: id, version: ++version, removed: !isOpen(c), summary: JSON.stringify(summarize(c)),
  };
  caseListeners.forEach((cb) => cb(change));
  if (to === "ESCALATED") emitAlert("ESCALATION", c, `${c.shortRef} escalated: nobody accepted`, true);
}

/** The scripted journey of the demo case (GM-106). */
export const SCRIPT: { to: CaseState; actor: string; reason?: string }[] = [
  { to: "DISPATCHING", actor: "triage" },
  { to: "ESCALATED", actor: "dispatcher", reason: "no acceptance within window" },
  { to: "ASSIGNED", actor: "Neha" },
  { to: "ON_SITE", actor: "Neha" },
  { to: "RESOLVED", actor: "Neha" },
];

/** Mocked subscription driver: every `intervalMs`, the demo case takes its next step (then resets and loops). */
export function startScenario(intervalMs = 5000, caseId = "case-6"): () => void {
  let step = 0;
  const timer = setInterval(() => {
    const next = SCRIPT[step];
    if (!next) {
      // Loop: put the demo case back to NEW so the demo keeps moving.
      const seed = SEED_CASES.find((c) => c.id === caseId);
      if (seed) {
        cases.set(caseId, clone(seed));
        const c = cases.get(caseId)!;
        caseListeners.forEach((cb) => cb({ cityId: CITY_ID, mode: "REAL", caseId, version: ++version, removed: false, summary: JSON.stringify(summarize(c)) }));
      }
      step = 0;
      return;
    }
    transition(caseId, next.to, next.actor, next.reason ?? null);
    step++;
  }, intervalMs);
  return () => clearInterval(timer);
}

function pushChange(c: Case): void {
  const change: CaseChange = { cityId: CITY_ID, mode: "REAL", caseId: c.id, version: ++version, removed: !isOpen(c), summary: JSON.stringify(summarize(c)) };
  caseListeners.forEach((cb) => cb(change));
}

/**
 * Mocked offer race on one case: all offers PENDING → first volunteer ACCEPTED, second LOST_RACE (a tap within the
 * same second), the rest WITHDRAWN → back to PENDING. Pushes onCaseChange after each step.
 */
export function startOfferRace(intervalMs = 4000, caseId = "case-3"): () => void {
  let step = 0;
  const timer = setInterval(() => {
    const c = cases.get(caseId);
    if (!c || c.offers.length === 0) return;
    const sorted = [...c.offers].sort((a, b) => a.rank - b.rank);
    const now = Date.now();
    if (step % 2 === 0) {
      sorted.forEach((o, i) => {
        o.state = i === 0 ? "ACCEPTED" : i === 1 ? "LOST_RACE" : "WITHDRAWN";
        o.respondedAt = new Date(Math.max(now, Date.parse(o.sentAt)) + (i === 1 ? 300 : 0)).toISOString();
      });
    } else {
      sorted.forEach((o) => { o.state = "PENDING"; o.sentAt = new Date(now).toISOString(); o.respondedAt = null; });
    }
    step++;
    pushChange(c);
  }, intervalMs);
  return () => clearInterval(timer);
}
