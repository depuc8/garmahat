import { describe, expect, it } from "vitest";
import { formatDistance, formatEta, itemsToGive, toggleOutcome } from "./format";
import { insidePatna, shouldSendFix } from "./position";
import { takeTokenFromUrl } from "./auth";
import { STRING_KEYS, t } from "./strings";

describe("format", () => {
  it("formats distance and eta", () => {
    expect(formatDistance(650)).toBe("650 m");
    expect(formatDistance(2300)).toBe("2.3 km");
    expect(formatDistance(null)).toBeNull();
    expect(formatEta(300)).toBe("5 min");
    expect(formatEta(10)).toBe("1 min");
  });
  it("gives only what the bag holds", () => {
    expect(itemsToGive([{ item: "blanket", quantity: 3 }, { item: "hot_drink", quantity: 1 }], [{ item: "blanket", quantity: 2 }, { item: "hot_drink", quantity: 0 }]))
      .toEqual([{ item: "blanket", quantity: 2 }]);
  });
  it("combines items with shelter but keeps 'nothing done' outcomes alone", () => {
    expect(toggleOutcome(["ITEMS_GIVEN"], "TAKEN_TO_SHELTER")).toEqual(["ITEMS_GIVEN", "TAKEN_TO_SHELTER"]);
    expect(toggleOutcome(["ITEMS_GIVEN", "TAKEN_TO_SHELTER"], "NOT_FOUND")).toEqual(["NOT_FOUND"]);
    expect(toggleOutcome(["NOT_FOUND"], "ITEMS_GIVEN")).toEqual(["ITEMS_GIVEN"]);
    expect(toggleOutcome(["ITEMS_GIVEN"], "ITEMS_GIVEN")).toEqual([]);
  });
});

describe("position", () => {
  it("knows Patna from elsewhere", () => {
    expect(insidePatna({ lat: 25.5941, lng: 85.1376 })).toBe(true);
    expect(insidePatna({ lat: 28.6, lng: 77.2 })).toBe(false);
  });
  it("throttles live fixes to one per 30 s", () => {
    expect(shouldSendFix(null, 1000)).toBe(true);
    expect(shouldSendFix(1000, 20_000)).toBe(false);
    expect(shouldSendFix(1000, 31_000)).toBe(true);
  });
});

describe("one-time link token", () => {
  it("is read from the query or the hash and removed from the address bar", () => {
    let replaced = "";
    const tok = takeTokenFromUrl({ search: "?token=abc&lang=hi", hash: "", pathname: "/" }, (u) => { replaced = u; });
    expect(tok).toBe("abc");
    expect(replaced).toBe("/?lang=hi");
    expect(takeTokenFromUrl({ search: "", hash: "#token=xyz", pathname: "/" })).toBe("xyz");
    expect(takeTokenFromUrl({ search: "", hash: "", pathname: "/" })).toBeNull();
  });
});

describe("strings", () => {
  it("never ask for a photo of a person (PRV-3)", () => {
    for (const k of STRING_KEYS) expect(t(k)).not.toMatch(/photo|picture|selfie|camera/i);
  });
});
