import type { StringKey } from "./strings";

/**
 * Case states in plain words. §4.6 says `stateLabel` is text in the reporter's language; we treat it as a case state
 * code when it is one and otherwise show it as given. To confirm with T18.
 */
const STATE_WORDS: Record<string, StringKey> = {
  NEW: "status.NEW", NEEDS_INFO: "status.NEEDS_INFO", DISPATCHING: "status.DISPATCHING", ESCALATED: "status.ESCALATED",
  ASSIGNED: "status.ASSIGNED", ON_SITE: "status.ON_SITE", RESOLVED: "status.RESOLVED", MERGED: "status.MERGED", CANCELLED: "status.CANCELLED",
};
export const FINAL_STATES = ["RESOLVED", "MERGED", "CANCELLED"];

export function statusKey(stateLabel: string): StringKey | null {
  return STATE_WORDS[stateLabel.toUpperCase()] ?? null;
}
export const isFinal = (stateLabel: string): boolean => FINAL_STATES.includes(stateLabel.toUpperCase());
