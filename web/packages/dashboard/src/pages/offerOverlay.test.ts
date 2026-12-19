import { describe, expect, it } from "vitest";
import type { Offer } from "@garmahat/shared";
import { OFFER_LINE_COLOR, latestOffers, offerLines } from "./offerOverlay";

const offer = (volunteerId: string, round: number, state: Offer["state"], sentAt = "2026-12-19T13:00:00Z"): Offer => ({
  id: `${volunteerId}-${round}`, volunteerId, volunteerName: volunteerId, round, state, rank: 1,
  travelTimeS: 180, timeSource: "straight", stockFit: 1, sentAt, expiresAt: sentAt, respondedAt: null,
  passReason: null, rankingReasons: "",
});
const pin = { lat: 25.603, lng: 85.137 };
const vol = (id: string, onDuty = true) => ({ id, onDuty, position: { lat: 25.6, lng: 85.14 } });

describe("offer overlay", () => {
  it("keeps each volunteer's latest offer", () => {
    const m = latestOffers([offer("aman", 1, "EXPIRED"), offer("aman", 2, "PENDING"), offer("priya", 1, "ACCEPTED")]);
    expect(m.get("aman")?.state).toBe("PENDING");
    expect(m.get("priya")?.state).toBe("ACCEPTED");
  });

  it("draws one line per offered volunteer, solid only when accepted", () => {
    const m = latestOffers([offer("aman", 1, "LOST_RACE"), offer("priya", 1, "ACCEPTED")]);
    const lines = offerLines(pin, m, [vol("aman"), vol("priya"), vol("hema")]);
    expect(lines.map((l) => [l.to === undefined, l.color, l.dashed])).toEqual([
      [false, OFFER_LINE_COLOR.LOST_RACE, true],
      [false, OFFER_LINE_COLOR.ACCEPTED, false],
    ]);
    expect(lines[0]?.from).toEqual(pin);
  });

  it("draws nothing without a case location", () => {
    expect(offerLines(null, latestOffers([offer("aman", 1, "PENDING")]), [vol("aman")])).toEqual([]);
  });
});
