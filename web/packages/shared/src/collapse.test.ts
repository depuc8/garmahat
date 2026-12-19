import { describe, expect, it } from "vitest";
import { collapseRepeats } from "./collapse";
import type { SimMessage } from "./types";

const msg = (id: string, body: string, kind = "interactive_buttons", direction: "in" | "out" = "out"): SimMessage => ({
  phoneId: "aman", id, direction, kind: kind as SimMessage["kind"], at: "2026-12-19T14:00:00Z",
  payload: JSON.stringify(kind === "text" ? { text: body } : { body, buttons: [{ id: "x", title: "Accept" }] }),
});

describe("collapseRepeats", () => {
  it("keeps only the latest request per case and lists the earlier ones", () => {
    const { hidden, earlier } = collapseRepeats([
      msg("1", "Garmahat request GM-0092: 2 × blanket"),
      msg("2", "Someone else took GM-0092", "text"),
      msg("3", "Garmahat अनुरोध GM-0092: 2 × blanket"),
      msg("4", "Garmahat request GM-0093: 1 × blanket"),
      msg("5", "Garmahat request GM-0092: escalated"),
    ]);
    expect([...hidden]).toEqual(["1", "3"]);
    expect(earlier.get("5")).toEqual({ ref: "GM-0092", ids: ["1", "3"] });
    expect(earlier.has("4")).toBe(false);
  });

  it("ignores inbound taps and messages without a case ref", () => {
    const { hidden } = collapseRepeats([msg("1", "GM-0092", "interactive_buttons", "in"), msg("2", "Pick one"), msg("3", "Pick one")]);
    expect(hidden.size).toBe(0);
  });
});
