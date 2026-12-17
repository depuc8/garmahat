// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { StatusChips, TimersBanner } from "./components/Layout";

afterEach(cleanup);

describe("header pieces", () => {
  it("renders the timers banner only when scaled", () => {
    const { rerender } = render(<TimersBanner scale={1} />);
    expect(screen.queryByRole("status")).toBeNull();
    rerender(<TimersBanner scale={10} />);
    expect(screen.getByRole("status")).toHaveTextContent("Timers ×10");
  });
  it("renders the stub and simulated chips", () => {
    render(<StatusChips status={{ timerScale: 1, testingMode: true, whatsappChannel: "SIMULATED", modelId: "stub-llm/1.0", weatherAgeMinutes: 3 }} />);
    expect(screen.getByText("Simulated phones")).toBeInTheDocument();
    expect(screen.getByText("AI triage: stub (Bedrock access pending)")).toBeInTheDocument();
  });
});
