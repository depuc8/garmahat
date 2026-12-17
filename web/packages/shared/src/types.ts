// Mirrors contracts GraphQL types (SimPhone, SimMessage, SimSendInput). Keep in sync exactly.
export type SimRole = "reporter" | "volunteer" | "shelter";
export type SimDirection = "in" | "out";

export type SimMessageKind =
  | "text"
  | "interactive_buttons"
  | "interactive_list"
  | "location_request"
  | "location"
  | "audio"
  | "image"
  | "interactive";

export interface SimPhone {
  id: string;
  label: string;
  role: string;
  number: string;
  language: string;
}

export interface SimMessage {
  phoneId: string;
  id: string;
  direction: SimDirection;
  kind: string;
  /** AWSJSON: a JSON-encoded string. Use parsePayload(). */
  payload: string;
  at: string;
}

export interface SimSendInput {
  phoneId: string;
  kind: string;
  text?: string;
  location?: { lat: number; lng: number };
  locationName?: string;
  mediaKey?: string;
  mimeType?: string;
  interactiveId?: string;
  interactiveTitle?: string;
  contextMessageId?: string;
  clientRequestId?: string;
}

export interface SimUploadUrl {
  url: string;
  key: string;
}

export type MediaKind = "audio" | "image";

// Payload shapes by kind.
export interface ButtonSpec { id: string; title: string }
export interface RowSpec { id: string; title: string; description?: string }
export type SimPayload =
  | { kind: "text"; text: string }
  | { kind: "interactive_buttons"; body: string; buttons: ButtonSpec[] }
  | { kind: "interactive_list"; body: string; button: string; rows: RowSpec[] }
  | { kind: "location_request"; body: string }
  | { kind: "location"; lat: number; lng: number; name?: string }
  | { kind: "audio"; mediaKey: string; durationS: number }
  | { kind: "image"; mediaKey: string }
  | { kind: "interactive"; id: string; title: string }
  | { kind: "unknown"; raw: unknown };
