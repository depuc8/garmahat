import { describe, expect, it } from "vitest";
import { buildTapInput, clampButtons, clampRows, parsePayload, truncate } from "./payload";

describe("limits", () => {
  it("truncates strings over the max with an ellipsis, total length = max", () => {
    expect(truncate("short", 20)).toBe("short");
    const t = truncate("x".repeat(30), 20);
    expect(Array.from(t)).toHaveLength(20);
    expect(t.endsWith("…")).toBe(true);
  });
  it("keeps at most 3 buttons, titles ≤20 chars, ids untouched", () => {
    const id = "O|R|CASE|1|1|V1|A";
    const out = clampButtons([
      { id, title: "A very long button title indeed" },
      { id: "b", title: "B" }, { id: "c", title: "C" }, { id: "d", title: "D" },
    ]);
    expect(out).toHaveLength(3);
    expect(Array.from(out[0]!.title).length).toBeLessThanOrEqual(20);
    expect(out[0]!.id).toBe(id);
  });
  it("keeps at most 10 list rows", () => {
    const rows = Array.from({ length: 14 }, (_, i) => ({ id: `r${i}`, title: `Row ${i}` }));
    expect(clampRows(rows)).toHaveLength(10);
  });
});

describe("payload parsing", () => {
  it("parses by kind and tolerates bad json", () => {
    expect(parsePayload({ kind: "text", payload: '{"text":"hi"}' })).toEqual({ kind: "text", text: "hi" });
    expect(parsePayload({ kind: "location", payload: '{"lat":25.6,"lng":85.1,"name":"x"}' })).toMatchObject({ lat: 25.6 });
    expect(parsePayload({ kind: "text", payload: "not json" }).kind).toBe("unknown");
  });
});

describe("tap → simSend mapping", () => {
  it("sends kind interactive with the exact id and the tapped message as context", () => {
    const id = "F|R|01JFQ8CASE|RESP|Y";
    expect(buildTapInput("p1", "m42", { id, title: "Yes" }, "req-1")).toEqual({
      phoneId: "p1", kind: "interactive", interactiveId: id, interactiveTitle: "Yes",
      contextMessageId: "m42", clientRequestId: "req-1",
    });
  });
});

describe("parsePayload AWSJSON shapes", () => {
  const text = { text: "hello" };
  it.each([
    ["object", text],
    ["JSON string", JSON.stringify(text)],
    ["double-encoded string", JSON.stringify(JSON.stringify(text))],
  ])("reads a %s payload", (_label, payload) => {
    expect(parsePayload({ kind: "text", payload: payload as unknown as string })).toEqual({ kind: "text", text: "hello" });
  });
});
