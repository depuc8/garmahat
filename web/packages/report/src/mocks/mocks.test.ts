import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";
import { setupServer } from "msw/node";
import { ApiError, ReportApi } from "../api";
import type { CreateReportRequest } from "../types";
import { handlers } from "./handlers";
import { CANCEL_WINDOW_MS, MOCK_QUESTION, cancel, createReport, resetMock } from "./store";

const server = setupServer(...handlers);
beforeAll(() => server.listen({ onUnhandledFrame: "error" }));
afterEach(resetMock);
afterAll(() => server.close());
const api = new ReportApi("http://localhost/api");
const req = (id = "req-1"): CreateReportRequest => ({ location: { lat: 25.6, lng: 85.14, accuracyM: 0, source: "map_pin" }, text: "demo", language: "en", clientRequestId: id });

describe("report API mocks (§4.6 shapes)", () => {
  it("POST /v1/reports returns 201 {caseRef,statusToken,whatsappLink} and is idempotent per clientRequestId", async () => {
    const a = await api.createReport(req());
    expect(a.caseRef).toMatch(/^GM-\d+$/);
    expect(a.whatsappLink).toMatch(/^https:\/\/wa\.me\/91000000\d+\?text=GM-/);
    expect(await api.createReport(req())).toEqual(a);
    expect((await api.createReport(req("req-2"))).caseRef).not.toBe(a.caseRef);
  });

  it("rejects a bad body with 400", async () => {
    const bad = { ...req(), location: { lat: 10, lng: 10, accuracyM: 0, source: "map_pin" as const } };
    await expect(api.createReport(bad)).rejects.toMatchObject({ status: 400 });
    await expect(api.createReport({ ...req(), text: "x".repeat(4001) })).rejects.toMatchObject({ status: 400 });
    await expect(api.createReport({ ...req(""), text: "x" })).rejects.toBeInstanceOf(ApiError);
  });

  it("GET status asks a question, then moves through the states to resolved", async () => {
    const { statusToken } = await api.createReport(req());
    const first = await api.getStatus(statusToken);
    expect(first).toMatchObject({ stateLabel: "NEEDS_INFO", question: MOCK_QUESTION });
    await api.answer(statusToken, MOCK_QUESTION, "yes");
    const seen: string[] = [];
    for (let i = 0; i < 6; i++) seen.push((await api.getStatus(statusToken)).stateLabel);
    expect(seen).toEqual(["DISPATCHING", "DISPATCHING", "ASSIGNED", "ON_SITE", "RESOLVED", "RESOLVED"]);
    const done = await api.getStatus(statusToken);
    expect(done.outcomeText).toBeTruthy();
  });

  it("404 for an unknown token", async () => {
    await expect(api.getStatus("nope")).rejects.toMatchObject({ status: 404 });
  });

  it("cancel works inside 10 minutes and returns 409 after", async () => {
    const { statusToken } = await api.createReport(req());
    expect(await api.cancel(statusToken)).toBe(true);
    expect((await api.getStatus(statusToken)).stateLabel).toBe("CANCELLED");
    const late = createReport(req("late"), Date.now() - CANCEL_WINDOW_MS - 1000);
    expect(cancel(late.statusToken)).toBe("late");
    expect(await api.cancel(late.statusToken)).toBe(false);
  });
});
