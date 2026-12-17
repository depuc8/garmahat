// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { setupServer } from "msw/node";
import { ReportApi } from "./api";
import { App, isRealWhatsAppLink } from "./App";
import { handlers } from "./mocks/handlers";
import { resetMock } from "./mocks/store";

// MapLibre needs WebGL; a button that drops a fixed Patna pin stands in for the map.
vi.mock("@garmahat/shared", async (orig) => {
  const real = await orig<typeof import("@garmahat/shared")>();
  return { ...real, MapView: ({ onPick }: { onPick?: (p: { lat: number; lng: number }) => void }) => (
    <button type="button" onClick={() => onPick?.({ lat: 25.6, lng: 85.14 })}>Drop pin</button>
  ) };
});

const server = setupServer(...handlers);
beforeAll(() => server.listen({ onUnhandledFrame: "error" }));
beforeEach(() => { resetMock(); window.location.hash = ""; });
afterEach(cleanup);
afterAll(() => server.close());

const mount = (props: Partial<React.ComponentProps<typeof App>> = {}) => {
  render(<App api={new ReportApi("http://localhost/api")} mocked pollMs={40} {...props} />);
  return userEvent.setup();
};

describe("report form", () => {
  it("is labelled a demo build and never asks for a photo", () => {
    mount();
    expect(screen.getByText(/Demo build/)).toBeInTheDocument();
    expect(document.querySelector('input[type="file"]')).toBeNull();
    expect(screen.getByText(/do not take or send pictures/)).toBeInTheDocument();
  });

  it("opens on the map pin first, then text, then contact", () => {
    mount();
    const order = [/1\. Where is the person/, /2\. What do you see/, /3\. Contact/].map((r) => screen.getByText(r));
    order.forEach((el, i) => { if (i > 0) expect(order[i - 1]!.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy(); });
  });

  it("will not send without a pin", async () => {
    const u = mount();
    await u.click(screen.getByRole("button", { name: "Send report" }));
    expect(await screen.findByText("Tap the map to drop a pin first.")).toBeInTheDocument();
  });

  it("asks for a phone number only after consent, and checks it", async () => {
    const u = mount();
    expect(screen.queryByLabelText("Your phone number")).toBeNull();
    await u.click(screen.getByRole("checkbox"));
    await u.click(screen.getByRole("button", { name: "Drop pin" }));
    await u.click(screen.getByRole("button", { name: "Send report" }));
    expect(await screen.findByText("Enter your number, or untick the box.")).toBeInTheDocument();
  });

  it("sends a pin-only report and then follows the status in plain words", async () => {
    const u = mount();
    await u.click(screen.getByRole("button", { name: "Drop pin" }));
    await u.click(screen.getByRole("button", { name: "Send report" }));
    expect(await screen.findByText(/Your reference: GM-/)).toBeInTheDocument();
    // The mock receipt links to the fake test range, which leads nowhere: no WhatsApp link is shown.
    expect(screen.queryByRole("link", { name: "Get updates on WhatsApp" })).toBeNull();
    expect(await screen.findByText("We need a little more information to help.")).toBeInTheDocument();
    await u.type(screen.getByLabelText("Your answer"), "yes");
    await u.click(screen.getByRole("button", { name: "Send answer" }));
    expect(await screen.findByText("A volunteer is on the way.", {}, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.getByText("A volunteer should arrive in about 8 min.")).toBeInTheDocument();
    expect(await screen.findByText(/Help was given/, {}, { timeout: 3000 })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("button", { name: "Cancel this report" })).toBeNull());
  });

  it("shows a clear message for an unknown status link", async () => {
    window.location.hash = "#/status/nope";
    mount();
    expect(await screen.findByText("We could not find this report. Check the link.")).toBeInTheDocument();
  });

  it("has a 'message us instead' placeholder", async () => {
    const u = mount();
    await u.click(screen.getByRole("button", { name: "Message us instead" }));
    expect(screen.getByText(/not connected in this demo/)).toBeInTheDocument();
  });
});

describe("WhatsApp link on the receipt", () => {
  it("shows real wa.me links and hides the fake test range", () => {
    expect(isRealWhatsAppLink("https://wa.me/919876543210?text=GM-0001")).toBe(true);
    expect(isRealWhatsAppLink("https://wa.me/910000000001?text=GM-0001")).toBe(false);
    expect(isRealWhatsAppLink("")).toBe(false);
  });
});
