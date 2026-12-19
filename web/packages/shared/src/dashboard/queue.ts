import type { CaseState, CaseSummary, OfferState, UrgencyLevel } from "./types";

const LEVEL_RANK: Record<UrgencyLevel, number> = { CRITICAL: 0, HIGH: 1, MEDIUM: 2, LOW: 3 };

export const URGENCY_COLOR: Record<UrgencyLevel, string> = {
  CRITICAL: "#FF6F5A", HIGH: "#FF9457", MEDIUM: "#F2C14E", LOW: "#3FDC85",
};

export const isEscalated = (c: Pick<CaseSummary, "escalated" | "state">): boolean => c.escalated || c.state === "ESCALATED";

/** Queue order: escalated first, then urgency level, then age (oldest first). Returns a new array. */
export function sortQueue(cases: readonly CaseSummary[]): CaseSummary[] {
  return [...cases].sort((a, b) => {
    const e = Number(isEscalated(b)) - Number(isEscalated(a));
    if (e !== 0) return e;
    const l = LEVEL_RANK[a.urgencyLevel] - LEVEL_RANK[b.urgencyLevel];
    if (l !== 0) return l;
    const t = Date.parse(a.createdAt) - Date.parse(b.createdAt);
    return t !== 0 ? t : a.id.localeCompare(b.id);
  });
}

export const CASE_STATE_LABEL: Record<CaseState, string> = {
  NEW: "New", NEEDS_INFO: "Needs info", DISPATCHING: "Dispatching", ESCALATED: "Escalated", ASSIGNED: "Assigned",
  ON_SITE: "On site", RESOLVED: "Resolved", MERGED: "Merged", CANCELLED: "Cancelled",
};

/** The schema's pending offer state is PENDING; the UI calls it "Offered". */
export const OFFER_STATE_LABEL: Record<OfferState, string> = {
  PENDING: "Offered", ACCEPTED: "Accepted", LOST_RACE: "Lost race", WITHDRAWN: "Withdrawn", EXPIRED: "Expired", PASSED: "Passed",
};

/** Ids of cases that are escalated now but were not in `prev`. `prev` null (first load) yields none. */
export function newEscalations(prev: ReadonlySet<string> | null, cases: readonly CaseSummary[]): string[] {
  if (!prev) return [];
  return cases.filter((c) => isEscalated(c) && !prev.has(c.id)).map((c) => c.id);
}
export const escalatedIds = (cases: readonly CaseSummary[]): Set<string> => new Set(cases.filter(isEscalated).map((c) => c.id));
