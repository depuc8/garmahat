// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it } from "vitest";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse } from "msw";
import { graphql } from "msw/graphql";
import { setupServer } from "msw/node";
import { App } from "./App";
import { createMockAuth } from "./auth";
import { VolunteerClient, fetchTransport } from "./client";
import { handlers } from "./mocks/handlers";
import { onMockChange, queueOffer, resetMock, setDuty } from "./mocks/store";

const server = setupServer(...handlers);
beforeAll(() => server.listen({ onUnhandledFrame: "bypass" }));
afterAll(() => server.close());
beforeEach(() => resetMock());
afterEach(() => { cleanup(); window.history.replaceState(null, "", "/"); });

const mount = async (url = "/?token=any-token") => {
  window.history.replaceState(null, "", url);
  const auth = createMockAuth();
  const client = new VolunteerClient(fetchTransport("http://localhost/graphql", () => auth.current()?.token ?? null));
  render(<App auth={auth} client={client} subscribe={onMockChange} demoOffer={() => queueOffer()} />);
  await screen.findByRole("switch", { name: "On duty" });
  return userEvent.setup();
};
const goOnDuty = async (u: ReturnType<typeof userEvent.setup>) => {
  await u.click(screen.getByRole("switch", { name: "On duty" }));
  await waitFor(() => expect(screen.getByRole("switch", { name: "On duty" })).toBeChecked());
};

describe("volunteer app on mocks", () => {
  it("shows the demo label and signs in with any token from the link", async () => {
    await mount();
    expect(screen.getByText(/Demo build/)).toBeInTheDocument();
    expect(window.location.search).toBe("");
  });

  it("asks for a link when there is no token", async () => {
    window.history.replaceState(null, "", "/");
    const auth = createMockAuth();
    render(<App auth={auth} client={new VolunteerClient(fetchTransport("http://localhost/graphql", () => null))} />);
    expect(await screen.findByText(/one-time link/)).toBeInTheDocument();
  });

  it("walks accept -> reached -> outcome, updating the bag", async () => {
    const u = await mount();
    await goOnDuty(u);
    await u.click(screen.getByRole("button", { name: /send me a test offer/ }));
    const accept = await screen.findByRole("button", { name: "Accept" });
    expect(screen.getByText("High").className).toContain("vol-u-");
    expect(screen.getByText(/away · about/)).toBeInTheDocument();
    await u.click(accept);
    await screen.findByRole("heading", { name: /Your task/ });
    await u.click(screen.getByRole("button", { name: "I have reached" }));
    await screen.findByText("How did it end?");
    await u.click(screen.getByRole("button", { name: "Gave items" }));
    await u.click(screen.getByRole("button", { name: "Save outcome" }));
    await screen.findByText(/Saved\. Thank you/);
    const bag = screen.getByRole("heading", { name: "Your bag" }).closest("section")!;
    expect(within(bag).getByText("× 3")).toBeInTheDocument();
  });

  it("explains a lost race and a withdrawn request clearly", async () => {
    const u = await mount();
    await goOnDuty(u);
    await u.click(screen.getByRole("button", { name: /send me a test offer/ }));
    await u.click(await screen.findByRole("button", { name: "Accept" })); // 1st: accepted
    await screen.findByRole("heading", { name: /Your task/ });
    await u.click(screen.getByRole("button", { name: "Release this request" }));
    await waitFor(() => expect(screen.queryByRole("heading", { name: /Your task/ })).toBeNull());
    await u.click(screen.getByRole("button", { name: /send me a test offer/ }));
    await u.click(await screen.findByRole("button", { name: "Accept" })); // 2nd: lost race
    expect(await screen.findByText(/Someone else accepted this one first/)).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Dismiss" }));
    await u.click(screen.getByRole("button", { name: /send me a test offer/ }));
    await u.click(await screen.findByRole("button", { name: "Accept" })); // 3rd: withdrawn
    expect(await screen.findByText(/This request was withdrawn/)).toBeInTheDocument();
  });

  it("offers the map pin vs live location choice with live behind a user tap", async () => {
    const u = await mount();
    expect(screen.getByRole("radio", { name: "Use map pin" })).toBeChecked();
    await u.click(screen.getByRole("radio", { name: "Use live location" }));
    expect(screen.getByRole("button", { name: "Start live location" })).toBeInTheDocument();
    expect(screen.getByText(/ask for permission when you tap start/)).toBeInTheDocument();
  });
});

describe("setDuty with an empty answer", () => {
  it("keeps the page and shows the new state from the next refresh (stage returns setDuty: null)", async () => {
    server.use(graphql.link("*/graphql").mutation("SetDuty", ({ variables }) => {
      setDuty(variables.onDuty as boolean);
      return HttpResponse.json({ data: { setDuty: null } });
    }));
    const u = await mount();
    await goOnDuty(u);
    expect(screen.queryByText(/Something went wrong/)).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Your bag" })).toBeInTheDocument();
    server.resetHandlers();
  });
});
