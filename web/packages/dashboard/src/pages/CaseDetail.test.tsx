// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Outlet, Route, Routes } from "react-router-dom";
import { setupServer } from "msw/node";
import { handlers } from "../mocks/handlers";
import { resetDash, getCase, startOfferRace } from "../mocks/dashStore";
import { CaseDetailPage, useCase } from "./CaseDetail";
import { OffersPanel } from "../components/OffersPanel";
import { TracePanel } from "../components/TracePanel";
import { dashClient } from "../client";
import type { CaseChange, Offer } from "@garmahat/shared";

const server = setupServer(...handlers);
beforeAll(() => server.listen({ onUnhandledFrame: "bypass" }));
afterEach(() => { cleanup(); resetDash(); vi.restoreAllMocks(); vi.useRealTimers(); });
afterAll(() => server.close());

const page = (id: string) => (
  <MemoryRouter initialEntries={[`/case/${id}`]}>
    <Routes><Route element={<Outlet context={{ status: null }} />}><Route path="/case/:id" element={<CaseDetailPage />} /></Route></Routes>
  </MemoryRouter>
);

const mkOffer = (n: number, name: string, state: Offer["state"], extra: Partial<Offer> = {}): Offer => ({
  id: `o${n}`, volunteerId: `v${n}`, volunteerName: name, round: 1, state, rank: n, travelTimeS: 300, timeSource: "route_matrix",
  stockFit: 1, sentAt: "2026-12-17T10:00:00.000Z", expiresAt: "2026-12-17T10:03:00.000Z", respondedAt: null, passReason: null,
  rankingReasons: JSON.stringify({ distance: "near" }), ...extra,
});

describe("live case detail", () => {
  it("one onCaseChange triggers one refetch and the chips update", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const spy = vi.spyOn(dashClient, "caseById");
    let fire: (c: CaseChange) => void = () => {};
    vi.spyOn(dashClient, "onCaseChange").mockImplementation((_c, _m, cb) => { fire = cb; return () => {}; });
    render(page("case-3"));
    const row = async (name: string) => (await screen.findByRole("rowheader", { name: new RegExp(name) })).closest("tr")!;
    expect(within(await row("Neha")).getByText("Offered")).toBeInTheDocument();
    expect(spy).toHaveBeenCalledTimes(1);

    const c = getCase("case-3")!;
    c.offers[0]!.state = "ACCEPTED"; c.offers[1]!.state = "LOST_RACE"; c.offers[1]!.respondedAt = new Date().toISOString();
    const change = { cityId: "patna", mode: "REAL", caseId: "case-3", version: 9, removed: false, summary: "{}" } as CaseChange;
    act(() => { fire(change); fire(change); fire({ ...change, caseId: "other" }); });
    await act(async () => { await vi.advanceTimersByTimeAsync(400); });
    await waitFor(() => expect(within(screen.getByRole("rowheader", { name: /Neha/ }).closest("tr")!).getByText("Accepted")).toBeInTheDocument());
    expect(within(screen.getByRole("rowheader", { name: /Ishaan/ }).closest("tr")!).getByText("Lost race")).toBeInTheDocument();
    expect(spy).toHaveBeenCalledTimes(2);
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Neha accepted"));
  });

  it("polls every 5 s while the subscription is down and stops on unmount", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const spy = vi.spyOn(dashClient, "caseById");
    let conn: (ok: boolean) => void = () => {};
    vi.spyOn(dashClient, "onCaseChange").mockImplementation(() => () => {});
    vi.spyOn(dashClient, "onConnection").mockImplementation((cb) => { conn = cb; return () => {}; });
    function Probe() { useCase("case-3"); return null; }
    const { unmount } = render(<Probe />);
    await vi.advanceTimersByTimeAsync(20_000);
    expect(spy).toHaveBeenCalledTimes(1); // connected: no polling
    act(() => conn(false));
    await vi.advanceTimersByTimeAsync(10_100);
    expect(spy).toHaveBeenCalledTimes(3);
    unmount();
    await vi.advanceTimersByTimeAsync(20_000);
    expect(spy).toHaveBeenCalledTimes(3);
  });

  it("the mocked race cycles PENDING → ACCEPTED / LOST_RACE / WITHDRAWN", () => {
    vi.useFakeTimers();
    const stop = startOfferRace(1000, "case-3");
    vi.advanceTimersByTime(1000);
    expect(getCase("case-3")!.offers.map((o) => o.state)).toEqual(["ACCEPTED", "LOST_RACE", "WITHDRAWN"]);
    vi.advanceTimersByTime(1000);
    expect(getCase("case-3")!.offers.map((o) => o.state)).toEqual(["PENDING", "PENDING", "PENDING"]);
    stop();
  });
});

describe("OffersPanel", () => {
  it("shows the race caption with ACCEPTED + LOST_RACE", () => {
    render(<OffersPanel offers={[
      mkOffer(1, "Aman", "ACCEPTED", { respondedAt: "2026-12-17T10:00:04.200Z" }),
      mkOffer(2, "Kabir", "LOST_RACE", { respondedAt: "2026-12-17T10:00:04.500Z" }),
      mkOffer(3, "Neha", "WITHDRAWN", { timeSource: "straight_line_fallback" }),
    ]} />);
    expect(screen.getByText("Race: Aman claimed first; 1 other tap refused by the claim transaction.")).toBeInTheDocument();
    expect(screen.getByText("+4.2 s")).toBeInTheDocument();
    expect(screen.getByText("≈ 5 min")).toBeInTheDocument();
    expect(screen.getAllByText("Why this order")).toHaveLength(3);
  });
  it("no caption without a loser", () => {
    render(<OffersPanel offers={[mkOffer(1, "Aman", "ACCEPTED")]} />);
    expect(screen.queryByText(/Race:/)).toBeNull();
  });
});

describe("TracePanel", () => {
  it("says so when trace is null", () => {
    render(<TracePanel trace={null} />);
    expect(screen.getByText("Trace not available yet.")).toBeInTheDocument();
  });
  it("renders safe links and the triage record without transcript text", () => {
    render(<TracePanel trace={{
      executionArn: "arn", executionConsoleUrl: "https://c/sfn", logsInsightsUrl: "https://c/logs", transcriptUrl: "https://c/t",
      triageRecord: JSON.stringify({ engine: "bedrock", modelId: "m-1", latencyMs: 812, transcript: "SECRET WORDS" }),
    }} />);
    for (const name of ["Step Functions execution", "CloudWatch Logs Insights (this case)", "Transcript"]) {
      const a = screen.getByRole("link", { name, hidden: true });
      expect(a).toHaveAttribute("target", "_blank");
      expect(a).toHaveAttribute("rel", "noopener noreferrer");
    }
    expect(screen.getByText("812 ms")).toBeInTheDocument();
    expect(screen.getByText("m-1")).toBeInTheDocument();
    expect(screen.queryByText(/SECRET/)).toBeNull();
  });
});
