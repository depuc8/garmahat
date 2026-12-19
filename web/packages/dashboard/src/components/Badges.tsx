import { CASE_STATE_LABEL, OFFER_STATE_LABEL, URGENCY_COLOR, type CaseState, type OfferState, type UrgencyLevel } from "@garmahat/shared";

export function UrgencyBadge({ level }: { level: UrgencyLevel }) {
  return <span className="gm-badge" style={{ borderColor: URGENCY_COLOR[level], color: URGENCY_COLOR[level] }}>{level}</span>;
}
export const StateBadge = ({ state }: { state: CaseState }) => <span className="gm-badge gm-badge-state">{CASE_STATE_LABEL[state]}</span>;
export const OfferBadge = ({ state }: { state: OfferState }) =>
  <span className={`gm-badge gm-offer-${state.toLowerCase()}`}>{OFFER_STATE_LABEL[state]}</span>;

export const fmtTime = (iso: string | null): string =>
  iso ? new Date(iso).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "—";
export const ageMin = (iso: string, now = Date.now()): number => Math.max(0, Math.floor((now - Date.parse(iso)) / 60_000));
