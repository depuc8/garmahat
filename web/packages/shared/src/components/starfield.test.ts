import { expect, it } from "vitest";
import { stars } from "./starfield";

it("repeats the same varied stars across every part of the sky tile", () => {
  const sky = stars();
  expect(stars()).toEqual(sky);
  const cells = new Set(sky.map(({ x, y }) => [Math.floor(x / 96), Math.floor(y / 96)].join(",")));
  expect(cells.size).toBe(64);
  expect(sky.some(({ radius, opacity }) => radius > 1 && opacity > 0.9)).toBe(true);
  expect(sky.some(({ radius, opacity }) => radius < 0.6 && opacity < 0.4)).toBe(true);
});
