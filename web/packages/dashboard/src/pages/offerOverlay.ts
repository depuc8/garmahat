import type { GeoPoint, MapLine, Offer, OfferState } from "@garmahat/shared";

// Who was notified for the selected case: one line per offered volunteer, coloured by the offer's state.
export const OFFER_LINE_COLOR: Record<OfferState, string> = {
  PENDING: "#F2B33D", ACCEPTED: "#3DDC84", LOST_RACE: "#8A8983", WITHDRAWN: "#8A8983", EXPIRED: "#8A8983", PASSED: "#8A8983",
};

/** The latest offer each volunteer got (highest round, then most recent). */
export function latestOffers(offers: Offer[]): Map<string, Offer> {
  const out = new Map<string, Offer>();
  for (const o of offers) {
    const had = out.get(o.volunteerId);
    if (!had || o.round > had.round || (o.round === had.round && o.sentAt > had.sentAt)) out.set(o.volunteerId, o);
  }
  return out;
}

export function offerLines(
  casePoint: GeoPoint | null | undefined,
  offers: Map<string, Offer>,
  volunteers: { id: string; position: GeoPoint | null; onDuty: boolean }[],
): MapLine[] {
  if (!casePoint) return [];
  return volunteers.flatMap((v) => {
    const o = offers.get(v.id);
    return o && v.position ? [{
      id: o.id, from: casePoint, to: v.position, color: OFFER_LINE_COLOR[o.state], dashed: o.state !== "ACCEPTED",
    }] : [];
  });
}
