// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { afterEach, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { Urgency } from "../components/Urgency";
import { SEED_CASES, SHELTERS, VOLUNTEERS, summarize } from "../mocks/dashData";
import { Overview, QueueItem } from "./Operations";

afterEach(cleanup);

it("explains the score, thresholds, red flags and local weather time", () => {
  render(<Urgency breakdown={{
    vulnerability: 32, cold: 20, exposure: 15, waiting: 8, score: 75, level: "CRITICAL",
    levelReason: "Critical by score", redFlags: ["not responsive"], apparentTemperatureC: 13.3,
    weatherObservedAt: new Date(2026, 11, 19, 19, 5).toISOString(),
  }} />);
  expect(screen.getByRole("img")).toHaveAccessibleName("vulnerability 32, cold 20, exposure 15, waiting 8");
  for (const text of ["35 medium", "55 high", "75 critical", "75/100", "Critical by score", "not responsive",
    "Feels like 13.3 °C · Open-Meteo, updated 7:05 PM"]) {
    expect(screen.getByText(text)).toBeVisible();
  }
});

it("waits for triage without drawing a zero score", () => {
  render(<Urgency breakdown={null} />);
  expect(screen.getByText("Scoring after triage…")).toBeVisible();
  expect(screen.queryByRole("img")).toBeNull();
});

const summary = summarize(SEED_CASES[0]!);
const snapshot = {
  cases: [summary, summary].map((c, i) => ({ ...c, id: String(i), urgencyLevel: "HIGH" as const })),
  volunteers: VOLUNTEERS, shelters: SHELTERS, collectionPoints: [], hotspots: [], surge: null,
};

it("counts open cases, on-duty statuses and active beds including reported zero", () => {
  render(<Overview snapshot={snapshot} />);
  const panel = screen.getByRole("region", { name: "Tonight in Patna" });
  for (const text of ["0 critical", "2 high", "0 medium", "0 low", "Volunteers on duty 5", "2 free · 2 busy · 1 stale",
    "Free shelter beds 12", "0 women-only beds", "Select a case in the queue or on the map."]) {
    expect(panel).toHaveTextContent(text);
  }
});

it("hides totals that depend on missing bed reports", () => {
  const unknown = { ...SHELTERS[1]!, freeBeds: null };
  render(<Overview snapshot={{ ...snapshot, shelters: [SHELTERS[0]!, unknown] }} />);
  expect(screen.queryByText(/Free shelter beds|women-only beds/)).toBeNull();
});

it("links the entire queue card and shows just now through the first minute", () => {
  const c = { ...summary, shortRef: "GM-1234", createdAt: new Date(Date.now() - 55000).toISOString(), peopleSummary: null };
  render(<MemoryRouter><QueueItem c={c} selected={false} /></MemoryRouter>);
  const card = screen.getByRole("link");
  expect(card).toHaveAccessibleName(/GM-1234/);
  expect(card).toHaveAttribute("href", `/cases/${c.id}`);
  expect(card).toHaveTextContent("just now");
  expect(card).toHaveTextContent("Waiting for report details…");
  expect(screen.queryByRole("button")).toBeNull();
});
