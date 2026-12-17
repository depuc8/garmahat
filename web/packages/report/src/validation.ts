import { PATNA_BOUNDS } from "@garmahat/shared";
import type { CreateReportRequest } from "./types";

/** Limits for the form. §4.6 gives no character limit for `text`; 4,000 matches the triage input cap (§6). To confirm with T18. */
export const MAX_TEXT = 4000;
export const MAX_PHONE_DIGITS = 15;
export const MAX_REQUEST_ID = 300;

export interface FormValues { pin: { lat: number; lng: number } | null; text: string; consent: boolean; phone: string }
export type FormErrorCode = "pin.required" | "pin.outside" | "text.tooLong" | "phone.required" | "phone.invalid";
export type FormErrors = Partial<Record<"pin" | "text" | "phone", FormErrorCode>>;

export function normalisePhone(raw: string): string {
  const digits = raw.replace(/[^\d]/g, "");
  return raw.trim().startsWith("+") ? `+${digits}` : digits;
}

export function validateForm(v: FormValues): FormErrors {
  const e: FormErrors = {};
  const [w, s, ea, n] = PATNA_BOUNDS;
  if (!v.pin) e.pin = "pin.required";
  else if (v.pin.lat < s || v.pin.lat > n || v.pin.lng < w || v.pin.lng > ea) e.pin = "pin.outside";
  if (v.text.length > MAX_TEXT) e.text = "text.tooLong";
  if (v.consent) {
    const digits = normalisePhone(v.phone).replace(/^\+/, "");
    if (!digits) e.phone = "phone.required";
    else if (digits.length < 10 || digits.length > MAX_PHONE_DIGITS) e.phone = "phone.invalid";
  }
  return e;
}

/** Builds the POST body. Text is optional; the phone number is sent only with consent. */
export function buildRequest(v: FormValues, clientRequestId: string, language: string): CreateReportRequest {
  if (Object.keys(validateForm(v)).length > 0 || !v.pin) throw new Error("invalid form");
  const req: CreateReportRequest = { location: { lat: v.pin.lat, lng: v.pin.lng, accuracyM: 0, source: "map_pin" }, language, clientRequestId };
  const text = v.text.trim();
  if (text) req.text = text;
  if (v.consent) req.phone = normalisePhone(v.phone);
  return req;
}
