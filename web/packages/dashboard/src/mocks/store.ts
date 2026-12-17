import type { SimMessage } from "@garmahat/shared";

const threads = new Map<string, SimMessage[]>();
const listeners = new Map<string, Set<(m: SimMessage) => void>>();
let counter = 0;

export const nextId = (): string => `m-${Date.now().toString(36)}-${++counter}`;
export const thread = (phoneId: string): SimMessage[] => threads.get(phoneId) ?? [];
export function append(m: SimMessage): void {
  threads.set(m.phoneId, [...thread(m.phoneId), m]);
}
export function clearAll(): void {
  threads.clear();
}
export function subscribe(phoneId: string, cb: (m: SimMessage) => void): () => void {
  const set = listeners.get(phoneId) ?? new Set();
  set.add(cb);
  listeners.set(phoneId, set);
  return () => void set.delete(cb);
}
/** Mock of the onSimMessage subscription: stores the message and pushes it to subscribers. */
export function publish(m: SimMessage): void {
  append(m);
  listeners.get(m.phoneId)?.forEach((cb) => cb(m));
}
