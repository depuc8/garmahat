import { Urgency } from "../components/Urgency";
import { useEffect, useRef, useState } from "react";
import { Link, useOutletContext, useParams } from "react-router-dom";
import { useInlineError, type LayoutContext } from "../components/Layout";
import { MapView, URGENCY_COLOR, isStubModel, maskTranscript, type Case, type CaseLocation, type ReportSummary } from "@garmahat/shared";
import { CITY, MODE, dashClient } from "../client";
import { OffersPanel } from "../components/OffersPanel";
import { AssignPanel } from "../components/AssignPanel";
import { TracePanel } from "../components/TracePanel";
import { StateBadge, UrgencyBadge, fmtTime } from "../components/Badges";

export const CASE_DEBOUNCE_MS = 300;
export const CASE_POLL_MS = 5_000;

/** Case detail kept live: onCaseChange for this id (debounced) triggers a refetch; polls every 5 s while the push channel is down. */
export function useCase(id: string | undefined) {
  const [state, setState] = useState<{ data: Case | null; error: string | null; loading: boolean }>({ data: null, error: null, loading: true });
  const [connected, setConnected] = useState(true);
  const loadRef = useRef<() => void>(() => {});
  const applyCaseRef = useRef<(c: Case) => void>(() => {});

  useEffect(() => {
    if (!id) return;
    let live = true;
    let revision = 0;
    const load = () => {
      const request = revision;
      return dashClient.caseById(id).then(
        (data) => live && request === revision && setState({ data, error: null, loading: false }),
        // A failed refetch keeps what is on screen.
        (e: unknown) => live && request === revision && setState((s) => ({ data: s.data, error: String(e), loading: false })),
      );
    };
    const applyCase = (data: Case) => {
      if (!live || data.id !== id) return;
      // A read started before the mutation returned could contain the old state.
      revision++;
      setState({ data, error: null, loading: false });
    };
    applyCaseRef.current = applyCase;
    loadRef.current = () => void load();
    void load();
    let timer: ReturnType<typeof setTimeout> | undefined;
    const off = dashClient.onCaseChange(CITY, MODE, (ch) => {
      if (ch.caseId !== id) return;
      clearTimeout(timer);
      timer = setTimeout(() => void load(), CASE_DEBOUNCE_MS);
    });
    const offConn = dashClient.onConnection(setConnected);
    return () => {
      live = false; clearTimeout(timer); off(); offConn();
      loadRef.current = () => {};
      applyCaseRef.current = () => {};
    };
  }, [id]);

  useEffect(() => {
    if (!id || connected) return;
    const t = setInterval(() => loadRef.current(), CASE_POLL_MS);
    return () => clearInterval(t);
  }, [id, connected]);

  // Navigating to another case must not show the previous one.
  const stale = state.data !== null && state.data.id !== id;
  return {
    data: stale ? null : state.data, error: state.error, loading: state.loading || stale, polling: !connected,
    applyCase: (c: Case) => applyCaseRef.current(c),
  };
}

export function CaseDetailPage() {
  const { id } = useParams();
  const { data: c, error, loading, polling, applyCase } = useCase(id);
  const { status } = useOutletContext<LayoutContext>();
  const shown = useInlineError(error);
  return (
    <main className="gm-page gm-detail">
      <p><Link to="/">← Operations</Link></p>
      {polling && <p className="gm-meta">Live updates paused, refreshing every 5 s.</p>}
      {shown && <p className="gm-error" role="alert">{shown}</p>}
      {loading && !error && <p className="gm-meta">Loading case…</p>}
      {!loading && !error && !c && <p className="gm-error" role="alert">Case “{id}” not found.</p>}
      {c && <CaseBody c={c} modelId={status?.modelId} onAssigned={applyCase} />}
    </main>
  );
}

/** Text for one report row: the transcript, else a label for what the report carried. */
export function reportText(r: ReportSummary, loc: CaseLocation | null): string {
  const text = maskTranscript(r.transcriptMasked);
  if (text) return text;
  if (r.voiceUrl) return "Voice note";
  if (loc && (loc.point || loc.landmark || loc.address)) {
    const place = loc.landmark ?? loc.address;
    return place ? `Location pin (${place})` : "Location pin";
  }
  return "(no text)";
}

// The case header uses the brand orange (as in the approved mockup); only CRITICAL switches to red.
const caseTheme = { CRITICAL: "gm-block-red", HIGH: "gm-block-orange", MEDIUM: "gm-block-orange", LOW: "gm-block-orange" };

export function CaseBody({ c, modelId, compact = false, onAssigned }: {
  c: Case;
  modelId?: string | null;
  compact?: boolean;
  onAssigned?: (updated: Case) => void;
}) {
  const point = c.location?.point;
  const { triage } = c;
  const ages = new Set([...(triage?.people.map((person) => person.ageGroup) ?? []), ...c.flags]
    .map((age) => age.toUpperCase()).filter((age) => ["ELDERLY", "CHILD", "INFANT", "ADULT"].includes(age)));
  const tags: string[] = [];
  if (triage) tags.push(`${triage.peopleCount} ${triage.peopleCount === 1 ? "person" : "people"}`);
  tags.push(...ages);
  for (const { item, quantity } of c.needs) {
    const label = quantity > 1 && /^blanket$/i.test(item) ? "Blankets" : item.replaceAll("_", " ");
    tags.push(`${label} ×${quantity}`);
  }
  if (c.medicalFlag) tags.push("Medical flag");

  return (
    <div className={compact ? "gm-case gm-case-compact" : "gm-case"}>
      <header className={`gm-case-h gm-block ${caseTheme[c.urgencyLevel]}`}>
        <div className="gm-label">
          <UrgencyBadge level={c.urgencyLevel} /> urgency · <StateBadge state={c.state} /> · Opened <time dateTime={c.createdAt}>{new Date(c.createdAt).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}</time>
        </div>
        <h1>{c.shortRef}</h1>
        <p>{c.peopleSummary || triage?.summaryEn || "Waiting for report details…"}</p>
        {tags.length > 0 && <ul className="gm-chips">
          {tags.map((tag, index) => <li className="gm-chip" key={index}>{tag}</li>)}
        </ul>}
      </header>
      <div className="gm-detail-grid">
        <div className="gm-detail-stack">
          <Urgency breakdown={c.scoreBreakdown} />
          <section aria-labelledby="tr-h">
            <h2 className="gm-label" id="tr-h">Reports · Phone numbers hidden</h2>
            {c.reports.length === 0 && <p className="gm-empty">No reports.</p>}
            {c.reports.map((r) => (
              <blockquote key={r.id} className="gm-quote">
                <div className="gm-label">
                  {r.channel === "SIMULATED_WHATSAPP" ? <span className="gm-chip">Simulated phone</span> : r.channel}
                  {" · "}<time dateTime={r.receivedAt}>{fmtTime(r.receivedAt)}</time>
                </div>
                <p>{reportText(r, c.location)}</p>
              </blockquote>
            ))}
            {triage && <p className="gm-triage">
              {isStubModel(modelId ?? triage.modelId) && <span className="gm-chip gm-chip-warn">AI: stub</span>}
              {" "}Triage · {triage.summaryEn} · confidence {Math.round(triage.confidence * 100)}%
            </p>}
          </section>

          <section aria-labelledby="tl-h">
            <h2 className="gm-label" id="tl-h">Timeline</h2>
            <ol className="gm-timeline">
              {c.timeline.items.map((e, i) => (
                <li key={`${e.at}-${i}`}>
                  <time dateTime={e.at}>{fmtTime(e.at)}</time>
                  <div><strong>{e.action}</strong> <span className="gm-meta">by {e.actor}{e.reason ? ` · ${e.reason}` : ""}</span></div>
                </li>
              ))}
            </ol>
          </section>

          <section aria-labelledby="sum-h">
            <h2 className="gm-label" id="sum-h">Summary</h2>
            <dl className="gm-case-facts">
              <div><dt>Needs</dt><dd>{c.needs.length ? c.needs.map((n) => `${n.quantity}× ${n.item}`).join(", ") : "—"}</dd></div>
              <div><dt>Place</dt><dd>{c.location?.landmark ?? c.location?.address ?? "—"}</dd></div>
              <div><dt>Assigned</dt><dd>{c.assignment ? `${c.assignment.volunteerName}${c.assignment.etaS ? `, ETA ${Math.round(c.assignment.etaS / 60)} min` : ""}` : "Nobody yet"}</dd></div>
              <div><dt>Medical flag</dt><dd>{c.medicalFlag ? "Yes" : "No"}</dd></div>
              {c.flags.length > 0 && <div><dt>Flags</dt><dd>{c.flags.join(", ")}</dd></div>}
            </dl>
            {point && !compact && <MapView marker={point} height={160} label={`Location of ${c.shortRef}`}
              pins={[{ id: c.id, kind: "case", lat: point.lat, lng: point.lng, color: URGENCY_COLOR[c.urgencyLevel], label: c.shortRef }]} />}
          </section>
        </div>

        <div className="gm-detail-stack">
          <OffersPanel offers={c.offers} />
          <section className="gm-case-actions gm-block gm-block-purple" aria-labelledby="actions-h">
            <h2 className="gm-label" id="actions-h">Coordinator actions</h2>
            {onAssigned && (c.state === "DISPATCHING" || c.state === "ESCALATED") &&
              <AssignPanel key={c.id} caseId={c.id} cityId={c.cityId} onAssigned={onAssigned} />}
            <TracePanel trace={c.trace} />
          </section>
        </div>
      </div>
    </div>
  );
}
