import { useEffect, useState } from "react";
import { Link, useOutletContext, useParams } from "react-router-dom";
import type { LayoutContext } from "../components/Layout";
import { MapView, URGENCY_COLOR, isStubModel, maskTranscript, type Case } from "@garmahat/shared";
import { CITY, MODE, dashClient } from "../client";
import { OfferBadge, StateBadge, UrgencyBadge, fmtTime } from "../components/Badges";

export function useCase(id: string | undefined) {
  const [state, setState] = useState<{ data: Case | null; error: string | null; loading: boolean }>({ data: null, error: null, loading: true });
  useEffect(() => {
    if (!id) return;
    let live = true;
    const load = () => dashClient.caseById(id).then(
      (data) => live && setState({ data, error: null, loading: false }),
      (e: unknown) => live && setState({ data: null, error: String(e), loading: false }),
    );
    void load();
    // Detail is re-fetched only when this case changes (PLAN §4.5).
    const off = dashClient.onCaseChange(CITY, MODE, (ch) => { if (ch.caseId === id) void load(); });
    return () => { live = false; off(); };
  }, [id]);
  return state;
}

export function CaseDetailPage() {
  const { id } = useParams();
  const { data: c, error, loading } = useCase(id);
  const { status } = useOutletContext<LayoutContext>();
  return (
    <main className="gm-page gm-detail">
      <p><Link to="/">← Operations</Link></p>
      {error && <p className="gm-error" role="alert">{error}</p>}
      {loading && !error && <p className="gm-meta">Loading case…</p>}
      {!loading && !error && !c && <p className="gm-error" role="alert">Case “{id}” not found.</p>}
      {c && <CaseBody c={c} modelId={status?.modelId} />}
    </main>
  );
}

export function CaseBody({ c, modelId, compact = false }: { c: Case; modelId?: string | null; compact?: boolean }) {
  const point = c.location?.point;
  return (
    <>
      <h1 className="gm-case-h">{c.shortRef} <UrgencyBadge level={c.urgencyLevel} /> <StateBadge state={c.state} /></h1>
      <div className={compact ? "gm-detail-stack" : "gm-detail-grid"}>
        <section className="gm-panel" aria-labelledby="sum-h">
          <h2 id="sum-h">Summary</h2>
          <p>{c.peopleSummary ?? "No summary yet"}</p>
          <dl className="gm-dl">
            <dt>Urgency score</dt><dd>{c.urgencyScore}{c.scoreBreakdown ? ` (${c.scoreBreakdown.levelReason})` : ""}</dd>
            <dt>Needs</dt><dd>{c.needs.length ? c.needs.map((n) => `${n.quantity}× ${n.item}`).join(", ") : "—"}</dd>
            <dt>Place</dt><dd>{c.location?.landmark ?? c.location?.address ?? "—"}</dd>
            <dt>Assigned</dt><dd>{c.assignment ? `${c.assignment.volunteerName}${c.assignment.etaS ? `, ETA ${Math.round(c.assignment.etaS / 60)} min` : ""}` : "Nobody yet"}</dd>
            <dt>Medical flag</dt><dd>{c.medicalFlag ? "Yes" : "No"}</dd>
            {c.triage && <><dt>Triage</dt><dd>{isStubModel(modelId ?? c.triage.modelId) && <span className="gm-chip gm-chip-warn">AI: stub</span>} {c.triage.summaryEn} · confidence {Math.round(c.triage.confidence * 100)}%</dd></>}
            {c.flags.length > 0 && <><dt>Flags</dt><dd>{c.flags.join(", ")}</dd></>}
          </dl>
          {point && !compact && <MapView marker={point} height={160} label={`Location of ${c.shortRef}`}
            pins={[{ id: c.id, kind: "case", lat: point.lat, lng: point.lng, color: URGENCY_COLOR[c.urgencyLevel], label: c.shortRef }]} />}
        </section>

        <section className="gm-panel" aria-labelledby="tr-h">
          <h2 id="tr-h">Reports (transcript, phone numbers hidden)</h2>
          {c.reports.length === 0 && <p className="gm-empty">No reports.</p>}
          {c.reports.map((r) => (
            <blockquote key={r.id} className="gm-quote">
              <p>{maskTranscript(r.transcriptMasked) || "(no text)"}</p>
              <footer className="gm-meta">{r.channel} · {fmtTime(r.receivedAt)}</footer>
            </blockquote>
          ))}
        </section>

        <section className="gm-panel" aria-labelledby="off-h">
          <h2 id="off-h">Offers</h2>
          {c.offers.length === 0 ? <p className="gm-empty">No offers sent yet.</p> : (
            <table className="gm-table">
              <thead><tr><th scope="col">Rank</th><th scope="col">Volunteer</th><th scope="col">State</th><th scope="col">Sent</th><th scope="col">Detail</th></tr></thead>
              <tbody>
                {[...c.offers].sort((a, b) => a.round - b.round || a.rank - b.rank).map((o) => (
                  <tr key={o.id}>
                    <td>{o.round}.{o.rank}</td><td>{o.volunteerName}</td><td><OfferBadge state={o.state} /></td>
                    <td>{fmtTime(o.sentAt)}</td>
                    <td>{o.passReason ? `Passed: ${o.passReason.toLowerCase().replace("_", " ")}` : o.travelTimeS ? `${Math.round(o.travelTimeS / 60)} min away` : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>

        <section className="gm-panel" aria-labelledby="tl-h">
          <h2 id="tl-h">Timeline</h2>
          <ol className="gm-timeline">
            {c.timeline.items.map((e, i) => (
              <li key={`${e.at}-${i}`}>
                <time dateTime={e.at}>{fmtTime(e.at)}</time> <strong>{e.action}</strong> <span className="gm-meta">by {e.actor}{e.reason ? ` · ${e.reason}` : ""}</span>
              </li>
            ))}
          </ol>
        </section>
      </div>
    </>
  );
}
