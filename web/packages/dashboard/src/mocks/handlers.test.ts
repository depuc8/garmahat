import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { setupServer } from "msw/node";
import { SimClient, type SimMessage } from "@garmahat/shared";
import { handlers } from "./handlers";
import { clearAll, subscribe } from "./store";

const server = setupServer(...handlers);
beforeAll(() => server.listen({ onUnhandledFrame: "error" }));
afterEach(() => { clearAll(); vi.useRealTimers(); });
afterAll(() => server.close());

const client = () => new SimClient({ endpoint: "http://localhost/graphql", subscribe });

describe("MSW sim mocks", () => {
  it("lists six phones, all with fake numbers", async () => {
    const phones = await client().simPhones();
    expect(phones.map((p) => p.label)).toEqual(["Deepak", "Aman", "Neha", "Kabir", "Shelter caretaker", "Spare reporter"]);
    for (const p of phones) expect(p.number).toMatch(/^\+91 00000 0\d{4}$/);
  });

  it("echoes the inbound message then emits ack, buttons, location request", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout"] });
    const c = client();
    const got: SimMessage[] = [];
    c.onSimMessage("sim-riya", (m) => got.push(m));
    const echoed = await c.simSend({ phoneId: "sim-riya", kind: "text", text: "help" });
    expect(echoed.direction).toBe("in");
    expect(JSON.parse(echoed.payload)).toEqual({ text: "help" });
    await vi.advanceTimersByTimeAsync(3000);
    expect(got.map((m) => m.kind)).toEqual(["text", "interactive_buttons", "location_request"]);
    expect((await c.simThread("sim-riya")).length).toBe(4);
  });
});
