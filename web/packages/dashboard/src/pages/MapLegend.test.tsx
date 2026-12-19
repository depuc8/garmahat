// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MapLegend } from "./MapLegend";

afterEach(() => { cleanup(); localStorage.clear(); });

describe("map legend", () => {
  it("names every pin kind, and offer lines only with a case selected", () => {
    const { rerender } = render(<MapLegend showLines={false} />);
    for (const text of ["critical", "low", "free", "on a case", "night shelter"]) expect(screen.getByText(text)).toBeInTheDocument();
    expect(screen.queryByText("accepted")).not.toBeInTheDocument();
    rerender(<MapLegend showLines />);
    expect(screen.getByText("accepted")).toBeInTheDocument();
  });

  it("folds away and remembers it", async () => {
    render(<MapLegend showLines={false} />);
    await userEvent.click(screen.getByRole("button", { name: /legend/i }));
    expect(screen.queryByText("critical")).not.toBeInTheDocument();
    cleanup();
    render(<MapLegend showLines={false} />);
    expect(screen.getByRole("button", { name: /legend/i })).toHaveAttribute("aria-expanded", "false");
  });
});
