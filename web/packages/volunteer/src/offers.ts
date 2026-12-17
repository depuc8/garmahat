import type { VolunteerOfferView } from "./types";

/** UI-side lifecycle of one offer. `sending` is optimistic and never stored by the server. */
export type OfferStatus = "offered" | "sending" | "accepted" | "passed" | "lost_race" | "withdrawn" | "expired";
export interface OfferUi { offer: VolunteerOfferView; status: OfferStatus; error: boolean }

export type OfferAction =
  | { type: "sync"; offers: VolunteerOfferView[] }
  | { type: "sending"; offerId: string }
  | { type: "result"; offerId: string; accept: boolean; outcome: string }
  | { type: "failed"; offerId: string }
  | { type: "tick"; now: number }
  | { type: "dismiss"; offerId: string };


/** Maps the free-form `OfferResponseResult.outcome` to a UI status. Unknown values count as a failure (null). */
export function statusFromOutcome(outcome: string, accept: boolean): OfferStatus | null {
  switch (outcome.toUpperCase()) {
    case "ACCEPTED": return "accepted";
    case "LOST_RACE": return "lost_race";
    case "WITHDRAWN": return "withdrawn";
    case "EXPIRED": return "expired";
    case "PASSED": return "passed";
    default: return accept ? null : "passed";
  }
}

export function offersReducer(state: OfferUi[], a: OfferAction): OfferUi[] {
  const set = (id: string, f: (o: OfferUi) => OfferUi) => state.map((o) => (o.offer.offerId === id ? f(o) : o));
  switch (a.type) {
    case "sync": {
      const incoming = new Set(a.offers.map((o) => o.offerId));
      const known = new Map(state.map((o) => [o.offer.offerId, o]));
      // An open offer that the server no longer lists was taken by someone else or the case closed: withdrawn.
      // An offer with our own answer in flight ("sending") is left for the response to settle.
      const kept = state.map((o) => (o.status === "offered" && !incoming.has(o.offer.offerId) ? { ...o, status: "withdrawn" as const, error: false } : o));
      const added = a.offers.filter((o) => !known.has(o.offerId)).map((offer) => ({ offer, status: "offered" as const, error: false }));
      return [...kept, ...added];
    }
    case "sending": return set(a.offerId, (o) => (o.status === "offered" ? { ...o, status: "sending", error: false } : o));
    case "result":
      return set(a.offerId, (o) => {
        if (o.status !== "sending" && o.status !== "offered") return o;
        const next = statusFromOutcome(a.outcome, a.accept);
        return next ? { ...o, status: next, error: false } : { ...o, status: "offered", error: true };
      });
    case "failed": return set(a.offerId, (o) => (o.status === "sending" ? { ...o, status: "offered", error: true } : o));
    case "tick":
      return state.map((o) => (o.status === "offered" && Date.parse(o.offer.expiresAt) <= a.now ? { ...o, status: "expired" } : o));
    case "dismiss": return state.filter((o) => o.offer.offerId !== a.offerId);
  }
}

export function secondsLeft(expiresAt: string, now: number): number {
  return Math.max(0, Math.ceil((Date.parse(expiresAt) - now) / 1000));
}
