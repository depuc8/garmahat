// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { Composer } from "./components/Composer";

afterEach(cleanup);

describe("composer layout", () => {
  it("text input uses the flexing gm-input class, which can shrink but keeps its share", () => {
    render(<Composer onText={() => {}} onPickLocation={() => {}} onAudioFile={() => {}} onImageFile={() => {}} />);
    expect(screen.getByLabelText("Message")).toHaveClass("gm-input");
    const css = readFileSync("src/theme.css", "utf8");
    expect(css).toMatch(/\.gm-input \{[^}]*flex: 1 1 auto;[^}]*min-width: 0;/);
    expect(css).toMatch(/\.gm-composer \.gm-icon \{[^}]*flex: none/);
    expect(css).toMatch(/\.gm-composer \.gm-btn \{[^}]*flex: none;[^}]*white-space: nowrap/);
    expect(css).toMatch(/minmax\(300px, 1fr\)/);
  });
});
