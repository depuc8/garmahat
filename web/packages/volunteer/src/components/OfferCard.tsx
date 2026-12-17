import { useState } from "react";
import { formatDistance, formatEta } from "../format";
import { secondsLeft, type OfferUi } from "../offers";
import { t } from "../strings";
import type { PassReason } from "../types";

const PASS_REASONS: PassReason[] = ["TOO_FAR", "NO_STOCK", "BUSY", "OTHER"];
const RESULT_KEY = { accepted: "offer.accepted", passed: "offer.passed", lost_race: "offer.lost_race", withdrawn: "offer.withdrawn", expired: "offer.expired" } as const;

export function OfferCard({ ui, now, onRespond, onDismiss }: {
  ui: OfferUi; now: number; onRespond: (accept: boolean, reason?: PassReason) => void; onDismiss: () => void;
}) {
  const [reason, setReason] = useState<PassReason | "">("");
  const { offer, status } = ui;
  const dist = formatDistance(offer.distanceM);
  const eta = formatEta(offer.etaS);
  const open = status === "offered" || status === "sending";
  return (
    <article className={`vol-card vol-offer vol-${offer.level.toLowerCase()}`} aria-labelledby={`o-${offer.offerId}`}>
      <header className="vol-row">
        <h3 id={`o-${offer.offerId}`}>{offer.landmark ?? offer.caseRef}</h3>
        <span className={`vol-urgency vol-u-${offer.level.toLowerCase()}`}>{t(`urgency.${offer.level}`)}</span>
      </header>
      {dist && eta && <p className="gm-meta">{t("offer.away", { distance: dist, eta })}</p>}
      <p>{offer.summary}</p>
      <p className="gm-meta">{t("offer.needs")}: {offer.needs.map((n) => `${n.quantity} × ${n.item.replace(/_/g, " ")}`).join(", ")}</p>
      {open ? (
        <>
          <p className="gm-meta" aria-live="off">{t("offer.timeLeft", { s: secondsLeft(offer.expiresAt, now) })}</p>
          {ui.error && <p className="gm-error" role="alert">{t("offer.error")}</p>}
          <div className="vol-actions">
            <button type="button" className="gm-btn gm-primary vol-big" disabled={status === "sending"} onClick={() => onRespond(true)}>
              {status === "sending" ? t("offer.sending") : t("offer.accept")}
            </button>
            <button type="button" className="gm-btn vol-big" disabled={status === "sending"} onClick={() => onRespond(false, reason || undefined)}>{t("offer.pass")}</button>
          </div>
          <label className="vol-field">
            <span className="gm-meta">{t("offer.passReason")}</span>
            <select value={reason} onChange={(e) => setReason(e.target.value as PassReason | "")} className="vol-select">
              <option value="">–</option>
              {PASS_REASONS.map((r) => <option key={r} value={r}>{t(`pass.${r}`)}</option>)}
            </select>
          </label>
        </>
      ) : (
        <div role="status" className={`vol-result vol-result-${status}`}>
          <p>{t(RESULT_KEY[status])}</p>
          {status !== "accepted" && <button type="button" className="gm-btn vol-big" onClick={onDismiss}>{t("offer.dismiss")}</button>}
        </div>
      )}
    </article>
  );
}
