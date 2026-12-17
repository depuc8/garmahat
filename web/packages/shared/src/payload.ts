import type { ButtonSpec, RowSpec, SimMessage, SimPayload, SimSendInput } from "./types";

export const MAX_BUTTONS = 3;
export const MAX_BUTTON_TITLE = 20;
export const MAX_LIST_ROWS = 10;
export const MAX_ROW_TITLE = 24;
export const MAX_ROW_DESCRIPTION = 72;

/** Truncate to max characters, ending in an ellipsis when cut. */
export function truncate(text: string, max: number): string {
  const chars = Array.from(text);
  return chars.length <= max ? text : chars.slice(0, max - 1).join("") + "…";
}

/** Display-side limits only: the id is never altered. */
export function clampButtons(buttons: ButtonSpec[]): ButtonSpec[] {
  return buttons.slice(0, MAX_BUTTONS).map((b) => ({ id: b.id, title: truncate(b.title, MAX_BUTTON_TITLE) }));
}

export function clampRows(rows: RowSpec[]): RowSpec[] {
  return rows.slice(0, MAX_LIST_ROWS).map((r) => ({
    id: r.id,
    title: truncate(r.title, MAX_ROW_TITLE),
    ...(r.description !== undefined ? { description: truncate(r.description, MAX_ROW_DESCRIPTION) } : {}),
  }));
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null;
}

export function parsePayload(msg: Pick<SimMessage, "kind" | "payload">): SimPayload {
  // AWSJSON may arrive as an object (client-side parsing) or as a JSON string,
  // possibly encoded twice by an older resolver; unwrap until it is an object.
  let raw: unknown = msg.payload;
  for (let i = 0; i < 2 && typeof raw === "string"; i++) {
    try {
      raw = JSON.parse(raw);
    } catch {
      return { kind: "unknown", raw: msg.payload };
    }
  }
  if (!isRecord(raw)) return { kind: "unknown", raw };
  const str = (k: string): string => (typeof raw[k] === "string" ? (raw[k] as string) : "");
  const num = (k: string): number => (typeof raw[k] === "number" ? (raw[k] as number) : 0);
  switch (msg.kind) {
    case "text":
      return { kind: "text", text: str("text") };
    case "interactive_buttons":
      return { kind: "interactive_buttons", body: str("body"), buttons: Array.isArray(raw.buttons) ? (raw.buttons as ButtonSpec[]) : [] };
    case "interactive_list":
      return { kind: "interactive_list", body: str("body"), button: str("button") || "Choose", rows: Array.isArray(raw.rows) ? (raw.rows as RowSpec[]) : [] };
    case "location_request":
      return { kind: "location_request", body: str("body") };
    case "location":
      return { kind: "location", lat: num("lat"), lng: num("lng"), name: str("name") || undefined };
    case "audio":
      return { kind: "audio", mediaKey: str("mediaKey"), durationS: num("durationS") };
    case "image":
      return { kind: "image", mediaKey: str("mediaKey") };
    case "interactive":
      return { kind: "interactive", id: str("id"), title: str("title") };
    default:
      return { kind: "unknown", raw };
  }
}

/** Tap on a button or list row → inbound "interactive" message with the exact payload id. */
export function buildTapInput(
  phoneId: string,
  contextMessageId: string,
  tapped: { id: string; title: string },
  clientRequestId: string = newRequestId(),
): SimSendInput {
  return {
    phoneId,
    kind: "interactive",
    interactiveId: tapped.id,
    interactiveTitle: tapped.title,
    contextMessageId,
    clientRequestId,
  };
}

export function newRequestId(): string {
  return globalThis.crypto?.randomUUID?.() ?? `req-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}
