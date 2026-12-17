import { describe, expect, it } from "vitest";
import { maskTranscript } from "./mask";

describe("maskTranscript", () => {
  it.each([
    "call me on +91 00000 00001 please",
    "my number is 0000000001",
    "+910000000001",
    "ring (0612) 000-0001 now",
    "00000-00001",
    "+91-00000-00001.",
  ])("hides phone numbers in %j", (s) => {
    const out = maskTranscript(s);
    expect(out).toContain("[number hidden]");
    expect(out).not.toMatch(/\d{4}/);
  });

  it("keeps ordinary text and short numbers", () => {
    const s = "Two people near Gandhi Maidan, about 3 blankets, ward 12";
    expect(maskTranscript(s)).toBe(s);
  });

  it("handles empty input", () => {
    expect(maskTranscript(null)).toBe("");
    expect(maskTranscript(undefined)).toBe("");
  });
});
