import type { SimMessage, SimSendInput } from "./types";

/** A message in a phone's thread. Optimistic ones carry the clientRequestId until the server confirms. */
export interface ThreadMessage extends SimMessage {
  pending?: boolean;
  failed?: boolean;
  clientRequestId?: string;
}

export type ThreadAction =
  | { type: "load"; messages: SimMessage[] }
  | { type: "receive"; message: SimMessage }
  | { type: "optimistic"; message: ThreadMessage }
  | { type: "confirm"; clientRequestId: string; message: SimMessage }
  | { type: "fail"; clientRequestId: string };

const time = (m: SimMessage): number => {
  const t = Date.parse(m.at);
  return Number.isNaN(t) ? 0 : t;
};

/** Stable sort by `at` (ties keep arrival order). */
function sorted(list: ThreadMessage[]): ThreadMessage[] {
  return list.map((m, i) => ({ m, i })).sort((a, b) => time(a.m) - time(b.m) || a.i - b.i).map((x) => x.m);
}

/** Insert a server message unless its id is already present (dedupe by id). */
function addServer(state: ThreadMessage[], message: SimMessage): ThreadMessage[] {
  return state.some((m) => m.id === message.id && !m.pending) ? state : sorted([...state, message]);
}

export function threadReducer(state: ThreadMessage[], action: ThreadAction): ThreadMessage[] {
  switch (action.type) {
    case "load": {
      const seen = new Set(action.messages.map((m) => m.id));
      const keep = state.filter((m) => m.pending || m.failed || !seen.has(m.id));
      return sorted([...action.messages, ...keep]);
    }
    case "receive":
      return addServer(state, action.message);
    case "optimistic":
      return state.some((m) => m.clientRequestId === action.message.clientRequestId)
        ? state
        : sorted([...state, { ...action.message, pending: true }]);
    case "confirm": {
      const without = state.filter((m) => m.clientRequestId !== action.clientRequestId);
      return addServer(without, action.message);
    }
    case "fail":
      return state.map((m) => (m.clientRequestId === action.clientRequestId ? { ...m, pending: false, failed: true } : m));
  }
}

/** Payload JSON the pipeline will echo for an inbound send; used for the optimistic bubble. */
export function optimisticPayload(i: SimSendInput): Record<string, unknown> {
  switch (i.kind) {
    case "text": return { text: i.text ?? "" };
    case "interactive": return { id: i.interactiveId ?? "", title: i.interactiveTitle ?? "" };
    case "location": return { lat: i.location?.lat ?? 0, lng: i.location?.lng ?? 0, name: i.locationName ?? "" };
    case "audio": return { mediaKey: i.mediaKey ?? "", durationS: 0 };
    case "image": return { mediaKey: i.mediaKey ?? "" };
    default: return {};
  }
}

export function optimisticMessage(input: SimSendInput, now: Date = new Date()): ThreadMessage {
  const clientRequestId = input.clientRequestId ?? "";
  return {
    phoneId: input.phoneId,
    id: `pending-${clientRequestId}`,
    direction: "in",
    kind: input.kind,
    payload: JSON.stringify(optimisticPayload(input)),
    at: now.toISOString(),
    pending: true,
    clientRequestId,
  };
}
