// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { Shelter } from "@garmahat/shared";
import { dashClient } from "../client";
import { SheltersPanel } from "./Operations";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const base: Shelter = {
  id: "s1", name: "Alpha shelter", type: "MIXED", point: { lat: 1, lng: 1 }, capacity: 20, freeBeds: 5,
  bedsUpdatedAt: "2026-12-17T10:30:00+05:30", fresh: true, openingHours: null, active: true, hasCaretaker: true,
};
const noCare: Shelter = { ...base, id: "s2", name: "Beta shelter", hasCaretaker: false, freeBeds: null, bedsUpdatedAt: null, fresh: false };

describe("SheltersPanel", () => {
  it("shows the button only for shelters with a caretaker", () => {
    render(<SheltersPanel shelters={[base, noCare]} />);
    expect(screen.getAllByRole("button", { name: "Ask for beds" })).toHaveLength(1);
    expect(screen.getByText("5 beds free")).toBeInTheDocument();
    expect(screen.getByText("beds unknown")).toBeInTheDocument();
  });

  it("shows a freshness chip when fresh and 'unconfirmed' otherwise", () => {
    render(<SheltersPanel shelters={[base, noCare, { ...base, id: "s3", name: "Gamma", fresh: false }]} />);
    expect(screen.getByText(/^updated \d{1,2}:\d{2}\s?[ap]m$/i)).toBeInTheDocument();
    expect(screen.getAllByText("unconfirmed")).toHaveLength(2);
  });

  it("calls promptBeds once and shows the status line without changing the count", async () => {
    let resolve!: (v: boolean) => void;
    const spy = vi.spyOn(dashClient, "promptBeds").mockReturnValue(new Promise((r) => { resolve = r; }));
    render(<SheltersPanel shelters={[base]} />);
    await userEvent.click(screen.getByRole("button", { name: "Ask for beds" }));
    expect(screen.getByRole("button", { name: "Ask for beds" })).toBeDisabled();
    resolve(true);
    expect(await screen.findByRole("status")).toHaveTextContent(/^Asked the caretaker at \d{1,2}:\d{2}\s?[ap]m$/i);
    expect(spy).toHaveBeenCalledExactlyOnceWith("s1");
    expect(screen.getByText("5 beds free")).toBeInTheDocument();
  });

  it("shows the error and re-enables the button", async () => {
    vi.spyOn(dashClient, "promptBeds").mockRejectedValue(new Error("No caretaker linked"));
    render(<SheltersPanel shelters={[base]} />);
    await userEvent.click(screen.getByRole("button", { name: "Ask for beds" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No caretaker linked");
    await waitFor(() => expect(screen.getByRole("button", { name: "Ask for beds" })).toBeEnabled());
    expect(screen.queryByRole("status")).toBeNull();
  });
});
