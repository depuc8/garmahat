import { describe, expect, it } from "vitest";
import { offersReducer, secondsLeft, statusFromOutcome, type OfferUi } from "./offers";
import { makeOffer } from "./mocks/data";

const NOW = Date.parse("2026-12-18T20:00:00Z");
const o1 = makeOffer(0, NOW);
const o2 = makeOffer(1, NOW);
const start = (): OfferUi[] => offersReducer([], { type: "sync", offers: [o1] });
const status = (s: OfferUi[], id = o1.offerId) => s.find((x) => x.offer.offerId === id)?.status;

describe("offer state transitions", () => {
  it("new offers start as offered; sync adds without duplicating", () => {
    let s = start();
    expect(status(s)).toBe("offered");
    s = offersReducer(s, { type: "sync", offers: [o1, o2] });
    expect(s).toHaveLength(2);
  });

  it("offered -> sending -> accepted", () => {
    let s = offersReducer(start(), { type: "sending", offerId: o1.offerId });
    expect(status(s)).toBe("sending");
    s = offersReducer(s, { type: "result", offerId: o1.offerId, accept: true, outcome: "ACCEPTED" });
    expect(status(s)).toBe("accepted");
  });

  it("offered -> lost race", () => {
    let s = offersReducer(start(), { type: "sending", offerId: o1.offerId });
    s = offersReducer(s, { type: "result", offerId: o1.offerId, accept: true, outcome: "LOST_RACE" });
    expect(status(s)).toBe("lost_race");
  });

  it("answer says withdrawn -> withdrawn", () => {
    let s = offersReducer(start(), { type: "sending", offerId: o1.offerId });
    s = offersReducer(s, { type: "result", offerId: o1.offerId, accept: true, outcome: "WITHDRAWN" });
    expect(status(s)).toBe("withdrawn");
  });

  it("server drops an open offer (taken or closed) -> withdrawn", () => {
    const s = offersReducer(start(), { type: "sync", offers: [] });
    expect(status(s)).toBe("withdrawn");
  });

  it("an answer in flight is not withdrawn by a sync that no longer lists it", () => {
    let s = offersReducer(start(), { type: "sending", offerId: o1.offerId });
    s = offersReducer(s, { type: "sync", offers: [] });
    expect(status(s)).toBe("sending");
    s = offersReducer(s, { type: "result", offerId: o1.offerId, accept: true, outcome: "ACCEPTED" });
    expect(status(s)).toBe("accepted");
  });

  it("offered -> expired once the deadline passes, not before", () => {
    const early = offersReducer(start(), { type: "tick", now: NOW + 89_000 });
    expect(status(early)).toBe("offered");
    const late = offersReducer(start(), { type: "tick", now: NOW + 90_000 });
    expect(status(late)).toBe("expired");
  });

  it("a pass is recorded as passed", () => {
    let s = offersReducer(start(), { type: "sending", offerId: o1.offerId });
    s = offersReducer(s, { type: "result", offerId: o1.offerId, accept: false, outcome: "PASSED" });
    expect(status(s)).toBe("passed");
  });

  it("network failure returns to offered with an error so the volunteer can retry", () => {
    let s = offersReducer(start(), { type: "sending", offerId: o1.offerId });
    s = offersReducer(s, { type: "failed", offerId: o1.offerId });
    expect(status(s)).toBe("offered");
    expect(s[0]?.error).toBe(true);
  });

  it("final states are not overwritten by late events", () => {
    let s = offersReducer(start(), { type: "sending", offerId: o1.offerId });
    s = offersReducer(s, { type: "result", offerId: o1.offerId, accept: true, outcome: "LOST_RACE" });
    s = offersReducer(s, { type: "result", offerId: o1.offerId, accept: true, outcome: "ACCEPTED" });
    s = offersReducer(s, { type: "tick", now: NOW + 999_999 });
    s = offersReducer(s, { type: "sync", offers: [] });
    expect(status(s)).toBe("lost_race");
  });

  it("dismiss removes the card", () => {
    expect(offersReducer(start(), { type: "dismiss", offerId: o1.offerId })).toEqual([]);
  });

  it("maps outcomes, treating an unknown accept result as a failure", () => {
    expect(statusFromOutcome("accepted", true)).toBe("accepted");
    expect(statusFromOutcome("SURPRISE", true)).toBeNull();
    expect(statusFromOutcome("SURPRISE", false)).toBe("passed");
  });

  it("counts down to zero", () => {
    expect(secondsLeft(o1.expiresAt, NOW)).toBe(90);
    expect(secondsLeft(o1.expiresAt, NOW + 200_000)).toBe(0);
  });
});
