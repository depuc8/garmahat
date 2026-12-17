import { describe, expect, it } from "vitest";
import { isFinal, statusKey } from "./status";
import { STRING_KEYS, t } from "./strings";

// Every CaseState in contracts/graphql/schema.graphql.
const CASE_STATES = ["NEW", "NEEDS_INFO", "DISPATCHING", "ESCALATED", "ASSIGNED", "ON_SITE", "RESOLVED", "MERGED", "CANCELLED"];

describe("status wording map", () => {
  it.each(CASE_STATES)("%s has plain words", (state) => {
    const key = statusKey(state);
    expect(key).not.toBeNull();
    const text = t(key!);
    expect(text.length).toBeGreaterThan(10);
    expect(text).not.toMatch(/[A-Z]_[A-Z]/); // no raw codes shown to the public
  });
  it("is case-insensitive and leaves unknown labels for the caller to show as given", () => {
    expect(statusKey("on_site")).toBe("status.ON_SITE");
    expect(statusKey("A volunteer is coming")).toBeNull();
  });
  it("knows when a case is over", () => {
    expect(["RESOLVED", "MERGED", "CANCELLED"].every(isFinal)).toBe(true);
    expect(["NEW", "ASSIGNED", "ON_SITE"].some(isFinal)).toBe(false);
  });
  it("never asks for a photo of a person", () => {
    for (const k of STRING_KEYS) expect(t(k)).not.toMatch(/upload|add a photo|take a photo|selfie/i);
  });
});
