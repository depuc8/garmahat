import { describe, expect, it } from "vitest";
import { sortQueue } from "./queue";
import type { CaseSummary } from "./types";

const mk = (id: string, o: Partial<CaseSummary>): CaseSummary => ({
  id, shortRef: id, state: "DISPATCHING", urgencyLevel: "MEDIUM", urgencyScore: 50, medicalFlag: false,
  point: null, peopleSummary: null, createdAt: "2026-12-17T20:00:00Z", escalated: false,
  assignedVolunteerName: null, flags: [], ...o,
});

describe("sortQueue", () => {
  it("puts escalated first, then urgency, then oldest first", () => {
    const sorted = sortQueue([
      mk("low-old", { urgencyLevel: "LOW", createdAt: "2026-12-17T18:00:00Z" }),
      mk("crit-new", { urgencyLevel: "CRITICAL", createdAt: "2026-12-17T21:00:00Z" }),
      mk("crit-old", { urgencyLevel: "CRITICAL", createdAt: "2026-12-17T19:00:00Z" }),
      mk("esc-low", { urgencyLevel: "LOW", escalated: true }),
      mk("esc-state", { urgencyLevel: "MEDIUM", state: "ESCALATED", createdAt: "2026-12-17T17:00:00Z" }),
      mk("high", { urgencyLevel: "HIGH" }),
    ]);
    expect(sorted.map((c) => c.id)).toEqual(["esc-state", "esc-low", "crit-old", "crit-new", "high", "low-old"]);
  });

  it("is stable on ties and does not mutate its input", () => {
    const input = [mk("b", {}), mk("a", {})];
    expect(sortQueue(input).map((c) => c.id)).toEqual(["a", "b"]);
    expect(input.map((c) => c.id)).toEqual(["b", "a"]);
  });
});
