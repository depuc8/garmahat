export const PATNA_CENTER = { lat: 25.5941, lng: 85.1376 };
/** [west, south, east, north] */
export const PATNA_BOUNDS: [number, number, number, number] = [85.03, 25.52, 85.25, 25.68];

export function clampToPatna(p: { lat: number; lng: number }): { lat: number; lng: number } {
  const [w, s, e, n] = PATNA_BOUNDS;
  return { lat: Math.min(n, Math.max(s, p.lat)), lng: Math.min(e, Math.max(w, p.lng)) };
}
