import { PATNA_BOUNDS } from "@garmahat/shared";
import type { GeoPoint } from "./types";

export const LIVE_MIN_INTERVAL_MS = 30_000;

export function insidePatna(p: GeoPoint): boolean {
  const [w, s, e, n] = PATNA_BOUNDS;
  return p.lat >= s && p.lat <= n && p.lng >= w && p.lng <= e;
}
/** Live fixes arrive often; send one at most every 30 s. */
export function shouldSendFix(lastSentAt: number | null, now: number): boolean {
  return lastSentAt === null || now - lastSentAt >= LIVE_MIN_INTERVAL_MS;
}
