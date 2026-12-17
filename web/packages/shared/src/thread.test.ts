import { describe, expect, it } from "vitest";
import { optimisticMessage, threadReducer, type ThreadMessage } from "./thread";
import { resilientSubscribe } from "./resilient";
import type { SimMessage } from "./types";

const server = (id: string, at: string, direction: "in" | "out" = "in"): SimMessage => ({
  phoneId: "p1", id, direction, kind: "text", payload: JSON.stringify({ text: id }), at,
});
const optimistic = (rid: string, at: string): ThreadMessage =>
  optimisticMessage({ phoneId: "p1", kind: "text", text: "hi", clientRequestId: rid }, new Date(at));

describe("threadReducer", () => {
  it("replaces the optimistic bubble with the server message", () => {
    let s = threadReducer([], { type: "optimistic", message: optimistic("r1", "2026-12-17T10:00:00Z") });
    expect(s).toHaveLength(1);
    expect(s[0]).toMatchObject({ pending: true, clientRequestId: "r1" });
    s = threadReducer(s, { type: "confirm", clientRequestId: "r1", message: server("srv1", "2026-12-17T10:00:01Z") });
    expect(s.map((m) => m.id)).toEqual(["srv1"]);
    expect(s[0]?.pending).toBeUndefined();
  });

  it("dedupes when the subscription delivers the message before and after the mutation result", () => {
    let s = threadReducer([], { type: "optimistic", message: optimistic("r1", "2026-12-17T10:00:00Z") });
    const m = server("srv1", "2026-12-17T10:00:01Z");
    s = threadReducer(s, { type: "receive", message: m });
    s = threadReducer(s, { type: "confirm", clientRequestId: "r1", message: m });
    s = threadReducer(s, { type: "receive", message: m });
    expect(s.map((x) => x.id)).toEqual(["srv1"]);
  });

  it("orders by at, whatever the arrival order", () => {
    let s = threadReducer([], { type: "receive", message: server("c", "2026-12-17T10:00:03Z") });
    s = threadReducer(s, { type: "receive", message: server("a", "2026-12-17T10:00:01Z") });
    s = threadReducer(s, { type: "load", messages: [server("b", "2026-12-17T10:00:02Z"), server("c", "2026-12-17T10:00:03Z")] });
    expect(s.map((x) => x.id)).toEqual(["a", "b", "c"]);
  });

  it("load keeps pending bubbles and marks failures", () => {
    let s = threadReducer([], { type: "optimistic", message: optimistic("r1", "2026-12-17T10:00:05Z") });
    s = threadReducer(s, { type: "load", messages: [server("a", "2026-12-17T10:00:01Z")] });
    expect(s.map((x) => x.id)).toEqual(["a", "pending-r1"]);
    s = threadReducer(s, { type: "fail", clientRequestId: "r1" });
    expect(s[1]).toMatchObject({ failed: true, pending: false });
  });
});

describe("resilientSubscribe", () => {
  it("reopens after an error with backoff and reports the reconnect", () => {
    const timers: (() => void)[] = [];
    const errs: ((e: unknown) => void)[] = [];
    let opened = 0;
    let reconnects = 0;
    const off = resilientSubscribe<string>(
      (_next, onError) => { opened += 1; errs.push(onError); return { close: () => undefined }; },
      () => undefined,
      { onReconnect: () => { reconnects += 1; }, setTimeoutImpl: (fn) => timers.push(fn), clearTimeoutImpl: () => undefined },
    );
    expect(opened).toBe(1);
    errs[0]?.(new Error("socket closed"));
    timers.shift()?.();
    expect(opened).toBe(2);
    expect(reconnects).toBe(1);
    off();
    errs[1]?.(new Error("late"));
    expect(timers).toHaveLength(0);
  });
});
