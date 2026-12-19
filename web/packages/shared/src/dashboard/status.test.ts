import { describe, expect, it } from "vitest";
import { isStubModel, statusChips, timersLabel } from "./status";
import { URGENCY_COLOR } from "./queue";
import { escalatedIds, newEscalations } from "./queue";
import type { CaseSummary, SystemStatus } from "./types";

const status = (o: Partial<SystemStatus> = {}): SystemStatus => ({
  timerScale: 1, testingMode: false, whatsappChannel: "LIVE", modelId: "apac.anthropic.claude", weatherAgeMinutes: null, ...o,
});

describe("stub chip", () => {
  it("detects stub model ids by prefix", () => {
    expect(isStubModel("stub-llm/1.0")).toBe(true);
    expect(isStubModel("Stub")).toBe(true);
    expect(isStubModel("apac.anthropic.claude-sonnet")).toBe(false);
    expect(isStubModel(null)).toBe(false);
  });
  it("shows the chips only when applicable", () => {
    expect(statusChips(null)).toEqual([]);
    expect(statusChips(status())).toEqual([]);
    expect(statusChips(status({ modelId: "stub-llm/1.0" })).map((c) => c.text)).toEqual(["AI triage: stub (Bedrock access pending)"]);
    expect(statusChips(status({ testingMode: true })).map((c) => c.text)).toEqual(["Simulated phones"]);
    expect(statusChips(status({ whatsappChannel: "SIMULATED", modelId: "stub-x" })).map((c) => c.id)).toEqual(["simulated-phones", "ai-stub"]);
  });
});

describe("timers banner", () => {
  it("is hidden at real time and shown when scaled", () => {
    expect(timersLabel(1)).toBeNull();
    expect(timersLabel(undefined)).toBeNull();
    expect(timersLabel(10)).toBe("Timers ×10");
    expect(timersLabel(60)).toBe("Timers ×60");
    expect(timersLabel(0.1)).toBe("Timers ×0.1");
  });
});

describe("urgency colours", () => {
  it("gives every level a distinct colour", () => {
    expect(URGENCY_COLOR).toEqual({ CRITICAL: "#FF6F5A", HIGH: "#FF9457", MEDIUM: "#F2C14E", LOW: "#3FDC85" });
    expect(new Set(Object.values(URGENCY_COLOR)).size).toBe(4);
  });
});

describe("new escalations", () => {
  const c = (id: string, escalated: boolean): CaseSummary => ({
    id, shortRef: id, state: escalated ? "ESCALATED" : "NEW", urgencyLevel: "HIGH", urgencyScore: 1, medicalFlag: false, point: null,
    peopleSummary: null, createdAt: "2026-12-17T20:00:00Z", escalated, assignedVolunteerName: null, flags: [],
  });
  it("ignores the first load and reports only newly escalated cases", () => {
    const first = [c("a", true), c("b", false)];
    expect(newEscalations(null, first)).toEqual([]);
    const seen = escalatedIds(first);
    expect(newEscalations(seen, [c("a", true), c("b", true), c("c", true)])).toEqual(["b", "c"]);
    expect(newEscalations(seen, first)).toEqual([]);
  });
});
