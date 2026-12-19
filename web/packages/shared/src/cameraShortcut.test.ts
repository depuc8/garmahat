// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { cameraShortcut } from "./components/MapView";

const key = (k: string, extra: Partial<KeyboardEvent> = {}, target: EventTarget | null = document.body) =>
  ({ key: k, ctrlKey: false, metaKey: false, altKey: false, target, ...extra });

describe("cameraShortcut", () => {
  it("maps G to the globe and P to the city, either case", () => {
    expect(cameraShortcut(key("g"))).toBe("globe");
    expect(cameraShortcut(key("P"))).toBe("city");
    expect(cameraShortcut(key("x"))).toBeNull();
  });

  it("ignores modified keys and typing in fields", () => {
    expect(cameraShortcut(key("p", { ctrlKey: true }))).toBeNull();
    expect(cameraShortcut(key("g", {}, document.createElement("input")))).toBeNull();
    expect(cameraShortcut(key("g", {}, document.createElement("textarea")))).toBeNull();
  });
});
