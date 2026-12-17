import { describe, expect, it } from "vitest";
import { createT, pickLocale } from "./i18n";

const msgs = { en: { a: "Hello {name}", b: "Only English" }, hi: { a: "Namaste {name}" } };

describe("i18n", () => {
  it("interpolates and falls back to English per key", () => {
    expect(createT(msgs, "en")("a", { name: "X" })).toBe("Hello X");
    expect(createT(msgs, "hi")("a", { name: "X" })).toBe("Namaste X");
    expect(createT(msgs, "hi")("b")).toBe("Only English");
  });
  it("picks a locale from ?lang or the browser", () => {
    expect(pickLocale("?lang=hi", "en-IN")).toBe("hi");
    expect(pickLocale("", "hi-IN")).toBe("hi");
    expect(pickLocale("", "fr")).toBe("en");
  });
});
