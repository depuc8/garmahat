import { describe, expect, it } from "vitest";
import { MAX_TEXT, buildRequest, normalisePhone, validateForm, type FormValues } from "./validation";

const ok: FormValues = { pin: { lat: 25.5941, lng: 85.1376 }, text: "", consent: false, phone: "" };

describe("report form validation (§4.6)", () => {
  it("requires a pin", () => {
    expect(validateForm({ ...ok, pin: null })).toEqual({ pin: "pin.required" });
  });
  it("rejects a pin outside Patna", () => {
    expect(validateForm({ ...ok, pin: { lat: 28.6, lng: 77.2 } })).toEqual({ pin: "pin.outside" });
  });
  it("accepts a pin with no text and no contact", () => {
    expect(validateForm(ok)).toEqual({});
  });
  it("caps the text", () => {
    expect(validateForm({ ...ok, text: "a".repeat(MAX_TEXT) })).toEqual({});
    expect(validateForm({ ...ok, text: "a".repeat(MAX_TEXT + 1) })).toEqual({ text: "text.tooLong" });
  });
  it("checks the phone only when the person consents", () => {
    expect(validateForm({ ...ok, phone: "junk" })).toEqual({});
    expect(validateForm({ ...ok, consent: true, phone: "" })).toEqual({ phone: "phone.required" });
    expect(validateForm({ ...ok, consent: true, phone: "12ab" })).toEqual({ phone: "phone.invalid" });
    expect(validateForm({ ...ok, consent: true, phone: "+91 00000 00123" })).toEqual({});
    expect(validateForm({ ...ok, consent: true, phone: "+" + "1".repeat(16) })).toEqual({ phone: "phone.invalid" });
  });
  it("normalises a phone number", () => {
    expect(normalisePhone(" +91 00000-00123 ")).toBe("+910000000123");
    expect(normalisePhone("00000 00123")).toBe("0000000123");
  });
});

describe("request body", () => {
  it("is a map-pin report with optional parts left out", () => {
    const r = buildRequest({ ...ok, text: "   " }, "req-1", "en");
    expect(r).toEqual({ location: { lat: 25.5941, lng: 85.1376, accuracyM: 0, source: "map_pin" }, language: "en", clientRequestId: "req-1" });
  });
  it("includes trimmed text, and the phone only with consent", () => {
    const withText = buildRequest({ ...ok, text: " man by the wall ", phone: "+91 00000 00123" }, "r", "en");
    expect(withText.text).toBe("man by the wall");
    expect(withText.phone).toBeUndefined();
    expect(buildRequest({ ...ok, consent: true, phone: "+91 00000 00123" }, "r", "en").phone).toBe("+910000000123");
  });
  it("refuses an invalid form", () => {
    expect(() => buildRequest({ ...ok, pin: null }, "r", "en")).toThrow();
  });
});
