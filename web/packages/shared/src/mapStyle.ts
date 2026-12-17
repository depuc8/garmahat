import type { StyleSpecification } from "maplibre-gl";

/** Plain dark background, no sources, no external requests. Pins are drawn as DOM markers on top. */
export const FALLBACK_MAP_STYLE: StyleSpecification = {
  version: 8,
  name: "garmahat-plain-dark",
  sources: {},
  layers: [{ id: "background", type: "background", paint: { "background-color": "#121a24" } }],
};

/** VITE_MAP_STYLE_URL (an Amazon Location style descriptor URL) when set and non-blank, else the offline fallback. */
export function resolveMapStyle(styleUrl: string | undefined | null): string | StyleSpecification {
  const url = styleUrl?.trim();
  return url ? url : FALLBACK_MAP_STYLE;
}

export const mapStyleFromEnv = (): string | StyleSpecification =>
  resolveMapStyle((import.meta as unknown as { env?: Record<string, string | undefined> }).env?.VITE_MAP_STYLE_URL);
