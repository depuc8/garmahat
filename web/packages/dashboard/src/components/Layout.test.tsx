// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { Layout } from "./Layout";

afterEach(cleanup);

describe("dashboard nav", () => {
  it("names the Garmahat mark", () => {
    render(<MemoryRouter><Layout /></MemoryRouter>);
    expect(within(screen.getByRole("banner")).getByRole("img", { name: "Garmahat" })).toBeVisible();
  });

  it("keeps the staff controls with the escalation toggle in the header", () => {
    render(<MemoryRouter><Layout session={{ user: "demo", signOut: () => {} }} /></MemoryRouter>);
    const header = within(screen.getByRole("banner"));
    expect(header.getByText("Signed in as demo")).toBeVisible();
    expect(header.getByRole("button", { name: "Sign out" })).toBeVisible();
    expect(header.getByRole("button", { name: /Escalation sound/ })).toBeVisible();
  });

  it("opens the phone simulator in a new tab", () => {
    render(<MemoryRouter><Layout /></MemoryRouter>);
    const link = screen.getByRole("link", { name: /Phone simulator/ });
    expect(link).toHaveAttribute("href", "/sim");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", expect.stringContaining("noopener"));
  });
});
