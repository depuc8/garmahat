import type { SimMessage } from "./types";

const REF = /GM-\d{3,}/;

function offerRef(m: SimMessage): string | null {
  if (m.direction !== "out" || m.kind !== "interactive_buttons") return null;
  try {
    const p = JSON.parse(m.payload) as { body?: string };
    return p.body?.match(REF)?.[0] ?? null;
  } catch { return null; }
}

/**
 * Repeat requests for the same case (dispatch rounds, escalation) collapse into the latest one.
 * Returns, for each case ref, the ids of the earlier requests, keyed by the id of the latest.
 */
export function collapseRepeats(messages: SimMessage[]): { hidden: Set<string>; earlier: Map<string, { ref: string; ids: string[] }> } {
  const byRef = new Map<string, string[]>();
  for (const m of messages) {
    const ref = offerRef(m);
    if (ref) byRef.set(ref, [...(byRef.get(ref) ?? []), m.id]);
  }
  const hidden = new Set<string>();
  const earlier = new Map<string, { ref: string; ids: string[] }>();
  for (const [ref, ids] of byRef) {
    if (ids.length < 2) continue;
    const before = ids.slice(0, -1);
    before.forEach((id) => hidden.add(id));
    earlier.set(ids[ids.length - 1] as string, { ref, ids: before });
  }
  return { hidden, earlier };
}
