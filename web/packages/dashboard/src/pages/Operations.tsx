import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { MapView, URGENCY_COLOR, isEscalated, sortQueue, type CaseSummary, type MapPin, type Shelter } from "@garmahat/shared";
import { useSnapshot } from "../hooks";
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

function SheltersPanel({ shelters }: { shelters: Shelter[] }) {
  return (
    <section className="gm-panel" aria-labelledby="shelters-h">
      <h2 id="shelters-h">Shelters</h2>
      <ul className="gm-list">
        {shelters.map((s) => (
          <li key={s.id} className="gm-shelter">
            <strong>{s.name}</strong>
            <span>{s.freeBeds === null ? "Beds unknown" : `${s.freeBeds} / ${s.capacity} beds free`}</span>
            <span className="gm-meta">{s.type.toLowerCase()}{s.fresh ? "" : " · count may be stale"}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function OperationsPage() {
  const { data, error } = useSnapshot();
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
    return [...cases, ...vols];
  }, [data, queue, selected]);
  const firstNormal = queue.findIndex((c) => !isEscalated(c));
  const escalatedCount = firstNormal === -1 ? queue.length : firstNormal;

  return (
    <main className="gm-ops">
      <section className="gm-mapcol" aria-label="Live map">
        <MapView pins={pins} height={560} label="Live map of cases and volunteers" />
        <p className="gm-legend gm-meta">
          Pins: {(["CRITICAL", "HIGH", "MEDIUM", "LOW"] as const).map((l) => (
            <span key={l}><i className="gm-swatch" style={{ background: URGENCY_COLOR[l] }} />{l.toLowerCase()} </span>
          ))}
          · Dots: volunteers (green free, blue busy, grey stale)
        </p>
      </section>
      <aside className="gm-side">
        {error && <p className="gm-error" role="alert">{error}</p>}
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
        {data && <SheltersPanel shelters={data.shelters} />}
      </aside>
    </main>
  );
}
