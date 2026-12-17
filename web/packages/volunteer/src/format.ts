import type { ItemQty, OutcomeCode } from "./types";

export function formatDistance(m: number | null): string | null {
  if (m === null) return null;
  return m < 1000 ? `${Math.max(10, Math.round(m / 10) * 10)} m` : `${(m / 1000).toFixed(1)} km`;
}
export function formatEta(s: number | null): string | null {
  return s === null ? null : `${Math.max(1, Math.round(s / 60))} min`;
}

export const OUTCOME_CODES: OutcomeCode[] = ["ITEMS_GIVEN", "TAKEN_TO_SHELTER", "DECLINED_HELP", "NOT_FOUND", "HANDED_TO_EMERGENCY", "ALREADY_HELPED"];

/** Items to record as given: what the case needs, limited to what is in the bag. */
export function itemsToGive(needs: ItemQty[], bag: ItemQty[]): ItemQty[] {
  const have = new Map(bag.map((b) => [b.item, b.quantity]));
  return needs
    .map((n) => ({ item: n.item, quantity: Math.min(n.quantity, have.get(n.item) ?? 0) }))
    .filter((n) => n.quantity > 0);
}

const EXCLUSIVE: OutcomeCode[] = ["NOT_FOUND", "HANDED_TO_EMERGENCY", "ALREADY_HELPED", "DECLINED_HELP"];
/** Items given and a shelter trip can go together; the "nothing was done here" outcomes stand alone. */
export function toggleOutcome(selected: OutcomeCode[], code: OutcomeCode): OutcomeCode[] {
  if (selected.includes(code)) return selected.filter((c) => c !== code);
  if (EXCLUSIVE.includes(code)) return [code];
  return [...selected.filter((c) => !EXCLUSIVE.includes(c)), code];
}
