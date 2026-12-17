import type { GeoPoint, ItemQty, OfferResponseResult, Volunteer, VolunteerCaseView, VolunteerOfferView, VolunteerSelf } from "../types";
import { MOCK_VOLUNTEER, RESPONSE_SCRIPT, caseFromOffer, makeOffer } from "./data";

interface State {
  volunteer: Volunteer;
  offers: { n: number; view: VolunteerOfferView }[];
  active: { n: number; view: VolunteerCaseView } | null;
  seq: number;
  answered: number;
  seen: Map<string, OfferResponseResult>;
}
const fresh = (): State => ({ volunteer: structuredClone(MOCK_VOLUNTEER), offers: [], active: null, seq: 0, answered: 0, seen: new Map() });
let s = fresh();
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((l) => l());

export const resetMock = () => { s = fresh(); };
/** Stands in for the `onMyEvents` push channel: the UI refetches `me` when this fires. */
export const onMockChange = (cb: () => void) => { listeners.add(cb); return () => { listeners.delete(cb); }; };

export function mockSelf(): VolunteerSelf {
  return { volunteer: structuredClone(s.volunteer), activeCase: s.active ? structuredClone(s.active.view) : null, pendingOffers: s.offers.map((o) => structuredClone(o.view)) };
}

/** Demo helper: pretend the dispatcher sent a new offer. */
export function queueOffer(now = Date.now()): void {
  if (!s.volunteer.onDuty || s.active) return;
  const n = s.seq++;
  s.offers.push({ n, view: makeOffer(n, now) });
  emit();
}

export function setDuty(onDuty: boolean, position?: GeoPoint, travelMode?: Volunteer["travelMode"]): VolunteerSelf {
  s.volunteer.onDuty = onDuty;
  s.volunteer.status = onDuty ? (s.active ? "BUSY" : "FREE") : "OFF_DUTY";
  if (travelMode) s.volunteer.travelMode = travelMode;
  if (position) Object.assign(s.volunteer, { position, positionSource: "MAP_PIN", positionAt: new Date().toISOString() });
  if (!onDuty) s.offers = [];
  emit();
  return mockSelf();
}

/** Like the real conditional write, only accepted while on duty. */
export function updatePosition(position: GeoPoint, source: Volunteer["positionSource"]): boolean {
  if (!s.volunteer.onDuty) return false;
  Object.assign(s.volunteer, { position, positionSource: source, positionAt: new Date().toISOString() });
  return true;
}

/** Idempotent per clientRequestId. */
export function respond(offerId: string, accept: boolean, clientRequestId: string): OfferResponseResult {
  const prior = s.seen.get(clientRequestId);
  if (prior) return prior;
  const idx = s.offers.findIndex((o) => o.view.offerId === offerId);
  let res: OfferResponseResult;
  if (idx < 0) res = { outcome: "WITHDRAWN", message: "The request was withdrawn." };
  else {
    const offer = s.offers[idx]!;
    s.offers.splice(idx, 1);
    if (!accept) res = { outcome: "PASSED", message: "Passed. Thank you." };
    else {
      res = RESPONSE_SCRIPT[s.answered++ % RESPONSE_SCRIPT.length]!;
      if (res.outcome === "ACCEPTED") {
        s.active = { n: offer.n, view: caseFromOffer(offer.view, offer.n, "ASSIGNED") };
        s.volunteer.status = "BUSY";
        s.volunteer.activeCaseId = s.active.view.caseId;
        s.offers = [];
      }
    }
  }
  s.seen.set(clientRequestId, res);
  emit();
  return res;
}

export function markReached(caseId: string): VolunteerCaseView | null {
  if (!s.active || s.active.view.caseId !== caseId) return null;
  s.active.view = { ...s.active.view, state: "ON_SITE" };
  emit();
  return s.active.view;
}

export function recordOutcome(caseId: string, itemsGiven: ItemQty[] = []): VolunteerCaseView | null {
  if (!s.active || s.active.view.caseId !== caseId) return null;
  const done = { ...s.active.view, state: "RESOLVED" as const };
  for (const g of itemsGiven) {
    const b = s.volunteer.bag.find((x) => x.item === g.item);
    if (b) b.quantity = Math.max(0, b.quantity - g.quantity);
  }
  s.active = null;
  s.volunteer.activeCaseId = null;
  s.volunteer.status = s.volunteer.onDuty ? "FREE" : "OFF_DUTY";
  emit();
  return done;
}

export function release(caseId: string): boolean {
  if (!s.active || s.active.view.caseId !== caseId) return false;
  s.active = null;
  s.volunteer.activeCaseId = null;
  s.volunteer.status = "FREE";
  emit();
  return true;
}
