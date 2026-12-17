// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";

const staffSignOut = vi.hoisted(() => vi.fn(() => Promise.resolve()));
vi.mock("@garmahat/shared/live", async (orig) => ({ ...(await orig<object>()), staffSignOut }));

import { Layout } from "./Layout";
import { OperationsPage } from "../pages/Operations";
import { CaseDetailPage, reportText } from "../pages/CaseDetail";
import { dashClient } from "../client";

afterEach(() => { cleanup(); vi.restoreAllMocks(); staffSignOut.mockClear(); });

const AUTH = "Error: Not Authorized to access mapSnapshot on type Query";
const app = (path: string) => (
  <MemoryRouter initialEntries={[path]}>
    <Routes><Route element={<Layout />}>
      <Route index element={<OperationsPage />} />
      <Route path="/cases/:id" element={<CaseDetailPage />} />
    </Route></Routes>
  </MemoryRouter>
);
const BANNER = /doesn't have coordinator access/;

describe("auth error banner", () => {
  it("shows one banner for several auth errors, and the button signs out", async () => {
    vi.spyOn(dashClient, "systemStatus").mockRejectedValue(new Error("Not Authorized to access systemStatus on type Query"));
    vi.spyOn(dashClient, "mapSnapshot").mockRejectedValue(new Error(AUTH));
    const listener = vi.fn();
    window.addEventListener("gm-staff-signed-out", listener);
    render(app("/"));
    await waitFor(() => expect(screen.getAllByRole("alert")).toHaveLength(1));
    expect(screen.getAllByText(BANNER)).toHaveLength(1);
    expect(screen.queryByText(/Not Authorized to access/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Sign out and sign in again" }));
    expect(staffSignOut).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(listener).toHaveBeenCalled());
    window.removeEventListener("gm-staff-signed-out", listener);
  });

  it("a case detail auth error also uses the single banner", async () => {
    vi.spyOn(dashClient, "systemStatus").mockRejectedValue(new Error("Not Authorized"));
    vi.spyOn(dashClient, "caseById").mockRejectedValue(new Error("Not Authorized to access case"));
    render(app("/cases/case-1"));
    await waitFor(() => expect(screen.getAllByRole("alert")).toHaveLength(1));
    expect(screen.getByText(BANNER)).toBeInTheDocument();
  });

  it("keeps non-auth errors as they were", async () => {
    vi.spyOn(dashClient, "systemStatus").mockResolvedValue(null as never);
    vi.spyOn(dashClient, "mapSnapshot").mockRejectedValue(new Error("GraphQL HTTP 500"));
    render(app("/"));
    expect(await screen.findByText("Error: GraphQL HTTP 500")).toBeInTheDocument();
    expect(screen.queryByText(BANNER)).toBeNull();
    expect(screen.queryByRole("button", { name: "Sign out and sign in again" })).toBeNull();
  });
});

describe("report rows", () => {
  const r = (extra = {}) => ({ id: "r", channel: "SIMULATED_WHATSAPP", receivedAt: "2026-12-17T10:00:00Z", transcriptMasked: null, voiceUrl: null, blurredImageUrl: null, ...extra });
  const loc = { point: { lat: 25.6, lng: 85.1 }, address: null, landmark: "Gandhi Maidan", zoneId: null, source: null };
  it("labels a location pin with the place name", () => {
    expect(reportText(r(), loc)).toBe("Location pin (Gandhi Maidan)");
    expect(reportText(r(), { ...loc, landmark: null })).toBe("Location pin");
  });
  it("labels audio without a transcript", () => {
    expect(reportText(r({ voiceUrl: "https://x/v.ogg" }), loc)).toBe("Voice note");
  });
  it("keeps (no text) when there is nothing", () => {
    expect(reportText(r(), null)).toBe("(no text)");
    expect(reportText(r({ transcriptMasked: "Two people under the bridge" }), loc)).toBe("Two people under the bridge");
  });
});
