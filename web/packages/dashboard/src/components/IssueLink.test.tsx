// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { IssueLinkDialog } from "./IssueLink";

const toCanvas = vi.hoisted(() => vi.fn(() => Promise.resolve()));
vi.mock("qrcode", () => ({ default: { toCanvas } }));
afterEach(cleanup);

describe("issue link dialog", () => {
  const link = { volunteerId: "v1", url: "https://example.invalid/v/#u=v1&t=tok", expiresAt: "2026-12-17T10:15:00Z" };
  it("renders the QR, the expiry note and copies the link", async () => {
    const writeText = vi.fn(() => Promise.resolve());
    const u = userEvent.setup();
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    const onClose = vi.fn();
    render(<IssueLinkDialog volunteerName="Priya" link={link} onClose={onClose} />);
    expect(screen.getByRole("dialog", { name: "Sign-in link for Priya" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /QR code/ })).toBeInTheDocument();
    expect(toCanvas).toHaveBeenCalledWith(expect.anything(), link.url, expect.anything());
    expect(screen.getByText(/expires in 15 min/)).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Copy" }));
    expect(writeText).toHaveBeenCalledWith(link.url);
    await waitFor(() => expect(screen.getByRole("button", { name: "Copied" })).toBeInTheDocument());
    await u.click(screen.getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalled();
  });
});
