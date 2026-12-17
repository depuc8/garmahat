import { describe, expect, it } from "vitest";
import { FALLBACK_MAP_STYLE, resolveMapStyle } from "./mapStyle";

describe("resolveMapStyle", () => {
  it("uses the configured style URL", () => {
    expect(resolveMapStyle(" https://maps.example/style.json ")).toBe("https://maps.example/style.json");
  });
  it("falls back to a tile-free style when unset or blank", () => {
    for (const v of [undefined, "", "  "]) expect(resolveMapStyle(v)).toBe(FALLBACK_MAP_STYLE);
    expect(FALLBACK_MAP_STYLE.sources).toEqual({});
  });
});
