import { useEffect, useRef, useState } from "react";
import { OFFER_STATE_LABEL, type Offer } from "@garmahat/shared";
import { fmtTime } from "./Badges";

const isStraight = (o: Offer): boolean => /straight/i.test(o.timeSource ?? "");

export function travelLabel(o: Offer): string {
  if (o.travelTimeS == null) return "—";
  return `${isStraight(o) ? "≈ " : ""}${Math.max(1, Math.round(o.travelTimeS / 60))} min`;
}

/** "+4.2 s" between sentAt and respondedAt; null while there is no response. */
export function respondedAfter(o: Offer): string | null {
  if (!o.respondedAt) return null;
  const s = (Date.parse(o.respondedAt) - Date.parse(o.sentAt)) / 1000;
  return Number.isFinite(s) ? `+${Math.max(0, s).toFixed(1)} s` : null;
}

/** Key/value list from the AWSJSON ranking reasons; tolerant of bad JSON. */
export function reasonPairs(raw: string): [string, string][] {
  try {
    const v: unknown = JSON.parse(raw);
    if (!v || typeof v !== "object" || Array.isArray(v)) return [];
    return Object.entries(v as Record<string, unknown>).map(([k, x]) => [k, typeof x === "object" ? JSON.stringify(x) : String(x)]);
  } catch {
    return [];
  }
}

/** One caption per round that has a winner and at least one refused tap. */
export function raceCaptions(offers: Offer[]): { round: number; text: string }[] {
  const rounds = [...new Set(offers.map((o) => o.round))].sort((a, b) => a - b);
  const out: { round: number; text: string }[] = [];
  for (const round of rounds) {
    const inRound = offers.filter((o) => o.round === round);
    const winner = inRound.find((o) => o.state === "ACCEPTED");
    const lost = inRound.filter((o) => o.state === "LOST_RACE").length;
    if (winner && lost >= 1) {
      out.push({ round, text: `Race: ${winner.volunteerName} claimed first; ${lost} other tap${lost === 1 ? "" : "s"} refused by the claim transaction.` });
    }
  }
  return out;
}

function Chip({ o, flash }: { o: Offer; flash: boolean }) {
  return (
    <span className={`gm-chip gm-ostate gm-ostate-${o.state.toLowerCase()}${flash ? " gm-flip" : ""}`}>
      {OFFER_STATE_LABEL[o.state]}
    </span>
  );
}

export function OffersPanel({ offers }: { offers: Offer[] }) {
  const prev = useRef<Map<string, Offer["state"]> | null>(null);
  const [flashed, setFlashed] = useState<Set<string>>(new Set());
  const [announce, setAnnounce] = useState("");

  useEffect(() => {
    const before = prev.current;
    prev.current = new Map(offers.map((o) => [o.id, o.state]));
    if (!before) return; // first load: nothing transitioned
    const changed = offers.filter((o) => before.get(o.id) !== o.state);
    setFlashed(new Set(changed.map((o) => o.id)));
    const won = changed.filter((o) => o.state === "ACCEPTED").map((o) => `${o.volunteerName} accepted`);
    if (won.length) setAnnounce(won.join(". "));
  }, [offers]);

  const rounds = [...new Set(offers.map((o) => o.round))].sort((a, b) => a - b);
  const captions = raceCaptions(offers);

  return (
    <section className="gm-block gm-block-dark gm-offers" aria-labelledby="off-h">
      <h2 className="gm-label" id="off-h">Offers</h2>
      <div className="gm-sr-only" aria-live="polite" role="status">{announce}</div>
      {offers.length === 0 ? <p className="gm-empty">No offers sent yet.</p> : (
        <table className="gm-offer-list">
          <thead className="gm-sr-only">
            <tr><th scope="col">Rank</th><th scope="col">Volunteer, travel and response</th><th scope="col">State</th></tr>
          </thead>
          {rounds.map((round) => (
            <tbody key={round}>
              <tr className="gm-round-row"><th scope="rowgroup" colSpan={3} className="gm-label">Round {round}</th></tr>
              {offers.filter((o) => o.round === round).sort((a, b) => a.rank - b.rank).map((o) => {
                const pairs = reasonPairs(o.rankingReasons);
                const resp = respondedAfter(o);
                return (
                  <tr key={o.id}>
                    <td className="gm-rank">{String(o.rank).padStart(2, "0")}</td>
                    <th scope="row">
                      {o.volunteerName}
                      <div className="gm-offer-meta">
                        <span>{travelLabel(o)}</span> · {fmtTime(o.sentAt)} → <span>{resp ?? (o.state === "PENDING" ? "waiting" : "—")}</span>
                      </div>
                      {pairs.length > 0 && (
                        <details className="gm-why">
                          <summary>Why this order</summary>
                          <dl className="gm-dl">{pairs.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
                        </details>
                      )}
                    </th>
                    <td><Chip o={o} flash={flashed.has(o.id)} />{o.passReason ? <span className="gm-meta"> {o.passReason.toLowerCase().replace("_", " ")}</span> : null}</td>
                  </tr>
                );
              })}
            </tbody>
          ))}
        </table>
      )}
      {captions.map((c) => <p key={c.round} className="gm-race-caption">{c.text}</p>)}
    </section>
  );
}
