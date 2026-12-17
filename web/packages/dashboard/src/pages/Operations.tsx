import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useOutletContext } from "react-router-dom";
import { useInlineError, type LayoutContext } from "../components/Layout";
import { CaseBody, useCase } from "./CaseDetail";
import { MapView, URGENCY_COLOR, isEscalated, sortQueue, type CaseSummary, type MapPin, type Shelter, type Volunteer } from "@garmahat/shared";
import { dashClient } from "../client";
import { playEscalationSound, useSnapshot } from "../hooks";
import { IssueLinkButton } from "../components/IssueLink";
import { StateBadge, UrgencyBadge, ageMin } from "../components/Badges";

function QueueItem({ c, selected, onSelect }: { c: CaseSummary; selected: boolean; onSelect: (id: string) => void }) {
  return (
    <div className={`gm-q-item${isEscalated(c) ? " gm-q-escalated" : ""}${selected ? " gm-q-selected" : ""}`}>
      <button type="button" className="gm-q-pick" aria-pressed={selected} onClick={() => onSelect(c.id)}>
        <span className="gm-q-top"><strong>{c.shortRef}</strong> <UrgencyBadge level={c.urgencyLevel} /> <StateBadge state={c.state} /></span>
        <span className="gm-q-sum">{c.peopleSummary ?? "No summary yet"}</span>
        <span className="gm-meta">
          {ageMin(c.createdAt)} min ago{c.medicalFlag ? " · medical flag" : ""}{c.assignedVolunteerName ? ` · ${c.assignedVolunteerName}` : ""}
        </span>
      </button>
      <Link to={`/cases/${c.id}`} className="gm-q-open">Open {c.shortRef}</Link>
    </div>
  );
}

function DetailPanel({ id, modelId }: { id: string | null; modelId: string | undefined }) {
  const { data, error, loading } = useCase(id ?? undefined);
  const shown = useInlineError(id ? error : null);
  return (
    <section className="gm-panel gm-detail-panel" aria-label="Case detail" tabIndex={-1}>
      {!id && <p className="gm-empty">Select a case in the queue or on the map.</p>}
      {shown && <p className="gm-error" role="alert">{shown}</p>}
      {id && loading && !error && <p className="gm-meta">Loading case…</p>}
      {id && !loading && !error && !data && <p className="gm-error" role="alert">Case not found.</p>}
      {data && <><p className="gm-meta"><Link to={`/cases/${data.id}`}>Open full page</Link></p><CaseBody c={data} modelId={modelId} compact /></>}
    </section>
  );
}

const hm = (iso: string) => new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit", hour12: true });

function ShelterRow({ s }: { s: Shelter }) {
  const [busy, setBusy] = useState(false);
  const [askedAt, setAskedAt] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const ask = async () => {
    setBusy(true); setErr(null);
    try {
      if (await dashClient.promptBeds(s.id)) setAskedAt(hm(new Date().toISOString()));
      else setErr("The request was not sent.");
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally { setBusy(false); }
  };
  const fresh = s.fresh && s.bedsUpdatedAt !== null;
  return (
    <li className="gm-shelter">
      <strong>{s.name}</strong>
      <span>{s.freeBeds === null ? "beds unknown" : `${s.freeBeds} beds free`}</span>
      <span className="gm-meta">
        {s.type.toLowerCase()} · {fresh
          ? <span className="gm-chip gm-chip-fresh">updated {hm(s.bedsUpdatedAt as string)}</span>
          : <span className="gm-chip gm-chip-stale">unconfirmed</span>}
      </span>
      {s.hasCaretaker && (
        <button type="button" className="gm-btn" disabled={busy} onClick={ask}>Ask for beds</button>
      )}
      {askedAt && <p className="gm-meta" role="status">Asked the caretaker at {askedAt}</p>}
      {err && <p className="gm-error" role="alert">{err}</p>}
    </li>
  );
}

export function SheltersPanel({ shelters }: { shelters: Shelter[] }) {
  return (
    <section className="gm-panel gm-shelters" aria-labelledby="shelters-h">
      <h2 id="shelters-h">Shelters</h2>
      <ul className="gm-list">{shelters.map((s) => <ShelterRow key={s.id} s={s} />)}</ul>
    </section>
  );
}

function VolunteersPanel({ volunteers }: { volunteers: Volunteer[] }) {
  return (
    <section className="gm-panel" aria-labelledby="vols-h">
      <h2 id="vols-h">Volunteers</h2>
      <ul className="gm-list">
        {volunteers.map((v) => (
          <li key={v.id} className="gm-vol">
            <span><strong>{v.name}</strong> <span className="gm-meta">{v.onDuty ? v.status.toLowerCase() : "off duty"}</span></span>
            <IssueLinkButton volunteer={v} />
          </li>
        ))}
      </ul>
    </section>
  );
}

export function OperationsPage() {
  const { status, soundOn } = useOutletContext<LayoutContext>();
  const soundRef = useRef(soundOn);
  useEffect(() => { soundRef.current = soundOn; });
  const [announce, setAnnounce] = useState("");
  const { data, error, polling } = useSnapshot((ids) => {
    setAnnounce(`${ids.length} new escalated ${ids.length === 1 ? "case" : "cases"}`);
    if (soundRef.current) playEscalationSound();
  });
  const shownError = useInlineError(error);
  const [selected, setSelected] = useState<string | null>(null);
  const queue = useMemo(() => sortQueue(data?.cases ?? []), [data]);
  const pins = useMemo<MapPin[]>(() => {
    if (!data) return [];
    const cases = queue.flatMap((c): MapPin[] => c.point ? [{
      id: c.id, kind: "case", lat: c.point.lat, lng: c.point.lng, color: URGENCY_COLOR[c.urgencyLevel],
      label: `${c.shortRef}, ${c.urgencyLevel}, ${c.state}`, selected: c.id === selected, onSelect: setSelected,
    }] : []);
    const vols = data.volunteers.flatMap((v): MapPin[] => v.position && v.onDuty ? [{
      id: v.id, kind: "volunteer", lat: v.position.lat, lng: v.position.lng,
      color: v.status === "FREE" ? "#4fd18b" : v.status === "STALE" ? "#6b7280" : "#8b9cff", label: `Volunteer ${v.name}, ${v.status.toLowerCase()}`,
    }] : []);
    const shelters = data.shelters.flatMap((s): MapPin[] => s.active ? [{
      id: s.id, kind: "shelter", lat: s.point.lat, lng: s.point.lng, color: "#8b9cff",
      label: `Shelter ${s.name}, ${s.freeBeds === null ? "beds unknown" : `${s.freeBeds} beds free`}`,
    }] : []);
    return [...cases, ...vols, ...shelters];
  }, [data, queue, selected]);
  const firstNormal = queue.findIndex((c) => !isEscalated(c));
  const escalatedCount = firstNormal === -1 ? queue.length : firstNormal;

  return (
    <main className="gm-ops">
      <section className="gm-mapcol" aria-label="Live map">
        <MapView pins={pins} height="100%" label="Live map of cases, volunteers and shelters" />
        <p className="gm-legend gm-meta">
          Pins: {(["CRITICAL", "HIGH", "MEDIUM", "LOW"] as const).map((l) => (
            <span key={l}><i className="gm-swatch" style={{ background: URGENCY_COLOR[l] }} />{l.toLowerCase()} </span>
          ))}
          · Dots: volunteers · Squares: shelters
        </p>
      </section>
      <aside className="gm-side">
        <p className="gm-sr" role="status">{announce}</p>
        {polling && <p className="gm-meta" role="status">Live updates paused: refreshing every 10 s</p>}
        {shownError && <p className="gm-error" role="alert">{shownError}</p>}
        {!data && !error && <p className="gm-meta">Loading…</p>}
        <section className="gm-panel" aria-labelledby="queue-h">
          <h2 id="queue-h">Queue <span className="gm-meta">({queue.length} open)</span></h2>
          {data && queue.length === 0 && <p className="gm-empty">No open cases.</p>}
          <ol className="gm-list">
            {queue.map((c, i) => (
              <li key={c.id} className="gm-q-wrap">
                {i === 0 && escalatedCount > 0 && <p className="gm-q-head">Pinned: escalated ({escalatedCount})</p>}
                {i === escalatedCount && escalatedCount > 0 && <p className="gm-q-head">By urgency, then age</p>}
                <QueueItem c={c} selected={c.id === selected} onSelect={setSelected} />
              </li>
            ))}
          </ol>
        </section>
        {data && <VolunteersPanel volunteers={data.volunteers} />}
        {data && <SheltersPanel shelters={data.shelters} />}
      </aside>
      <DetailPanel id={selected} modelId={status?.modelId} />
    </main>
  );
}
