// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { setupServer } from "msw/node";
import { SimClient } from "@garmahat/shared";
import { handlers } from "../mocks/handlers";
import { clearAll, subscribe } from "../mocks/store";
import { SimPage } from "./Sim";

const server = setupServer(...handlers);
beforeAll(() => server.listen({ onUnhandledFrame: "bypass" }));
afterEach(() => { cleanup(); clearAll(); });
afterAll(() => server.close());

const client = () => new SimClient({ endpoint: "http://localhost/graphql", subscribe });

describe("simulator in mock mode", () => {
  it("renders all six phones with the fixed banner", async () => {
    render(<MemoryRouter><SimPage client={client()} /></MemoryRouter>);
    await waitFor(() => expect(screen.getAllByRole("region", { name: /Simulated phone:/ })).toHaveLength(6));
    expect(screen.getAllByRole("heading").map((h) => h.textContent)).toEqual([
      "Deepak", "Spare reporter", "Aman", "Kabir", "Neha", "Shelter caretaker",
    ]);
    expect(screen.getByRole("note")).toHaveTextContent("Simulated phones");
    expect(screen.getByRole("note")).toHaveTextContent(
      "Messages enter the same AWS pipeline as WhatsApp: End User Messaging Social event format → SNS → SQS → Lambda.",
    );
  });

  it("puts riya before even an alphabetically earlier reporter", async () => {
    const c = client();
    const phones = await c.simPhones();
    c.simPhones = async () => phones.map((p) => {
      if (p.id === "sim-riya") return { ...p, id: "riya" };
      return p.role === "reporter" ? { ...p, label: "Backup" } : p;
    }).reverse();
    render(<MemoryRouter><SimPage client={c} /></MemoryRouter>);
    expect((await screen.findAllByRole("heading"))[0]).toHaveTextContent("Deepak");
  });

  it("hides zz-* test phones unless ?test=1", async () => {
    const c = client();
    const real = await c.simPhones();
    c.simPhones = async () => [...real, { id: "zz-ui", label: "UI smoke", role: "reporter", number: "+91 00000 00098", language: "en" }];
    render(<MemoryRouter><SimPage client={c} /></MemoryRouter>);
    await waitFor(() => expect(screen.getAllByRole("region", { name: /Simulated phone:/ })).toHaveLength(real.length));
    cleanup();
    render(<MemoryRouter initialEntries={["/sim?test=1"]}><SimPage client={c} /></MemoryRouter>);
    expect(await screen.findByRole("region", { name: "Simulated phone: UI smoke" })).toBeInTheDocument();
  });

  it("sends a text optimistically and shows the server echo once", async () => {
    render(<MemoryRouter><SimPage client={client()} /></MemoryRouter>);
    const riya = await screen.findByRole("region", { name: "Simulated phone: Deepak" });
    await userEvent.type(within(riya).getByLabelText("Message"), "help{enter}");
    await waitFor(() => expect(riya.querySelectorAll('[data-kind="text"].gm-in')).toHaveLength(1));
    expect(riya.querySelector(".gm-pending")).toBeNull();
  });

  it("uploads a photo (simUploadUrl → PUT → simSend with mediaKey)", async () => {
    URL.createObjectURL = () => "blob:photo";
    // jsdom Blobs cannot go through Node's fetch, so the S3 PUT is answered here; GraphQL still goes through MSW.
    const puts: string[] = [];
    const fetchImpl = ((url: string | URL | Request, init?: RequestInit) => {
      if (String(url).startsWith("https://sim-media.invalid/")) { puts.push(String(url)); return Promise.resolve(new Response(null, { status: 200 })); }
      return fetch(url, init);
    }) as typeof fetch;
    render(<MemoryRouter><SimPage client={new SimClient({ endpoint: "http://localhost/graphql", subscribe, fetchImpl })} /></MemoryRouter>);
    const riya = await screen.findByRole("region", { name: "Simulated phone: Deepak" });
    const input = riya.querySelector('input[type=file][accept="image/*"]') as HTMLInputElement;
    await userEvent.upload(input, new File(["x"], "p.png", { type: "image/png" }), { applyAccept: false });
    await waitFor(() => expect(riya.querySelectorAll('[data-kind="image"].gm-in')).toHaveLength(1));
    expect(puts).toHaveLength(1);
  });
});

describe("demo scenes", () => {
  it("shows only the scene's phones and keeps the others mounted but hidden", async () => {
    render(<MemoryRouter><SimPage client={client()} /></MemoryRouter>);
    await waitFor(() => expect(screen.getAllByRole("region", { name: /Simulated phone:/ })).toHaveLength(6));
    await userEvent.click(screen.getByRole("button", { name: "Volunteers" }));
    const names = () => screen.getAllByRole("region", { name: /Simulated phone:/ }).map((r) => r.getAttribute("aria-label"));
    expect(names()).toEqual(["Simulated phone: Deepak", "Simulated phone: Aman", "Simulated phone: Kabir", "Simulated phone: Neha"]);
    expect(screen.getByRole("button", { name: "Volunteers" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(screen.getByRole("button", { name: "Shelter" }));
    expect(names()).toEqual(["Simulated phone: Deepak", "Simulated phone: Shelter caretaker"]);
    expect(screen.getAllByRole("region", { name: /Simulated phone:/, hidden: true })).toHaveLength(6);
  });

  it("opens a scene from the address bar", async () => {
    render(<MemoryRouter initialEntries={["/sim?scene=report"]}><SimPage client={client()} /></MemoryRouter>);
    await waitFor(() => expect(screen.getAllByRole("region", { name: /Simulated phone:/ })).toHaveLength(2));
  });
});

describe("standalone simulator page", () => {
  it("has no dashboard nav, shows banner and an Open dashboard link in a new tab", async () => {
    render(<MemoryRouter><SimPage client={client()} /></MemoryRouter>);
    await screen.findByRole("region", { name: "Simulated phone: Deepak" });
    expect(screen.queryByRole("navigation", { name: "Main" })).toBeNull();
    expect(screen.getByRole("note")).toHaveTextContent("Simulated phones");
    const link = screen.getByRole("link", { name: /Open dashboard/ });
    expect(link).toHaveAttribute("href", "/");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", expect.stringContaining("noopener"));
  });
});
