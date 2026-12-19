import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useOutletContext } from "react-router-dom";
import { useInlineError, type LayoutContext } from "../components/Layout";
import { CaseBody, useCase } from "./CaseDetail";
import { MapView, OFFER_STATE_LABEL, URGENCY_COLOR, isEscalated, sortQueue, type CaseSummary, type MapLine, type MapPin, type MapSnapshot, type Shelter, type Volunteer } from "@garmahat/shared";
import { dashClient } from "../client";
import { playEscalationSound, useSnapshot } from "../hooks";
import { IssueLinkButton } from "../components/IssueLink";
import { StateBadge, UrgencyBadge, ageMin } from "../components/Badges";
import { OFFER_LINE_COLOR, latestOffers, offerLines } from "./offerOverlay";

const levels = ["CRITICAL", "HIGH", "MEDIUM", "LOW"] as const;

export function QueueItem({ c, selected }: { c: CaseSummary; selected: boolean }) {
  const minutes = ageMin(c.createdAt);
  return (
    <Link to={`/cases/${c.id}`} className={`gm-q-item${isEscalated(c) ? " gm-q-escalated" : ""}${selected ? " gm-q-selected" : ""}`}>
      <span><strong>{c.shortRef}</strong> <UrgencyBadge level={c.urgencyLevel} /> <StateBadge state={c.state} /></span>
      <span>{c.peopleSummary?.trim() || "Waiting for report details…"}</span>
      <span className="gm-meta">
        {minutes ? `${minutes} min ago` : "just now"}{c.medicalFlag ? " · medical flag" : ""}{c.assignedVolunteerName ? ` · ${c.assignedVolunteerName}` : ""}
      </span>
    </Link>
  );
}

function freeBeds(shelters: Shelter[]) {
  let total = 0;
  for (const shelter of shelters) {
    if (shelter.freeBeds === null) return null;
    total += shelter.freeBeds;
  }
  return total;
}

export function Overview({ snapshot }: { snapshot: MapSnapshot }) {
  const duty = snapshot.volunteers.filter((v) => v.onDuty);
  const stale = duty.filter((v) => v.status === "STALE").length;
  const shelters = snapshot.shelters.filter((s) => s.active);
  const beds = freeBeds(shelters);
  const women = freeBeds(shelters.filter((s) => s.type === "WOMEN"));
  return (
    <section className="gm-panel gm-detail-panel gm-overview gm-block gm-block-orange" aria-labelledby="overview-h">
      <h2 id="overview-h">Tonight in Patna</h2>
      <h3 className="gm-label">Open cases</h3>
      <ul className="gm-levels">
        {levels.map((level) => (
          <li key={level} style={{ color: URGENCY_COLOR[level] }}>
            <strong>{snapshot.cases.filter((c) => c.urgencyLevel === level).length}</strong> {level.toLowerCase()}
          </li>
        ))}
      </ul>
      <h3 className="gm-label">Volunteers on duty <strong>{duty.length}</strong></h3>
      <p>{duty.filter((v) => v.status === "FREE").length} free · {duty.filter((v) => v.status === "BUSY").length} busy
        {stale > 0 && ` · ${stale} stale`}
      </p>
      {(beds !== null || women !== null) && <>
        <h3 className="gm-label">Free shelter beds {beds !== null && <strong>{beds}</strong>}</h3>
        {women !== null && <p>{women} women-only beds</p>}
        {shelters.some((s) => !s.fresh) && <p className="gm-meta">Some bed reports are unconfirmed.</p>}
      </>}
      <p className="gm-hint">Select a case in the queue or on the map.</p>
    </section>
  );
}

function DetailPanel({ detail, modelId }: { detail: ReturnType<typeof useCase>; modelId: string | undefined }) {
  const { data, error, loading } = detail;
  const shown = useInlineError(error);
  return (
    <section className="gm-panel gm-detail-panel" aria-label="Case detail" tabIndex={-1}>
      {shown && <p className="gm-error" role="alert">{shown}</p>}
      {loading && !error && <p className="gm-meta">Loading case…</p>}
      {!loading && !error && !data && <p className="gm-error" role="alert">Case not found.</p>}
      {data && <><p className="gm-meta"><Link to={`/cases/${data.id}`}>Open full page</Link></p><CaseBody c={data} modelId={modelId} compact /></>}
    </section>
  );
}

const plural = (item: string, n: number) => (n === 1 || /s$/.test(item) ? item : `${item}s`);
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
    <section className="gm-panel gm-shelters gm-block gm-block-shelter" aria-labelledby="shelters-h">
      <h2 id="shelters-h">Shelters</h2>
      <ul className="gm-list">{shelters.map((s) => <ShelterRow key={s.id} s={s} />)}</ul>
    </section>
  );
}

function VolunteersPanel({ volunteers }: { volunteers: Volunteer[] }) {
  return (
    <section className="gm-panel gm-vols gm-block gm-block-purple" aria-labelledby="vols-h">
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
  const detail = useCase(selected ?? undefined);
  const chosen = detail.data;
  const offered = useMemo(() => latestOffers(chosen?.offers ?? []), [chosen]);
  const selectedPoint = queue.find((c) => c.id === selected)?.point ?? null;
  const lines = useMemo<MapLine[]>(
    () => (chosen ? offerLines(selectedPoint, offered, data?.volunteers ?? []) : []),
    [chosen, selectedPoint, offered, data],
  );
  const pins = useMemo<MapPin[]>(() => {
    if (!data) return [];
    const cases = queue.flatMap((c): MapPin[] => c.point ? [{
      id: c.id, kind: "case", lat: c.point.lat, lng: c.point.lng, color: URGENCY_COLOR[c.urgencyLevel],
      label: `${c.shortRef}, ${c.urgencyLevel}, ${c.state}`,
      title: `${c.shortRef} · ${c.urgencyLevel} ${c.urgencyScore}`,
      dot: URGENCY_COLOR[c.urgencyLevel],
      details: [
        c.peopleSummary ?? "Waiting for report details",
        `${c.state.toLowerCase().replaceAll("_", " ")} · ${c.assignedVolunteerName ? `assigned to ${c.assignedVolunteerName}` : "nobody assigned yet"}`,
        `Reported ${hm(c.createdAt)}${c.medicalFlag ? " · medical flag" : ""}`,
      ], selected: c.id === selected, onSelect: setSelected,
    }] : []);
    const vols = data.volunteers.flatMap((v): MapPin[] => {
      if (!v.position || !v.onDuty) return [];
      // With a case selected: ring the volunteers who got an offer, fade the ones who were not notified.
      const offer = chosen ? offered.get(v.id) : undefined;
      const note = !chosen ? [] : offer
        ? [`${OFFER_STATE_LABEL[offer.state]} · round ${offer.round} for ${chosen.shortRef}`]
        : [`Not notified for ${chosen.shortRef}`];
      return [{
      id: v.id, kind: "volunteer", dim: chosen !== null && !offer, ring: offer ? OFFER_LINE_COLOR[offer.state] : undefined, lat: v.position.lat, lng: v.position.lng,
      color: v.status === "FREE" ? "#4fd18b" : v.status === "STALE" ? "#6b7280" : "#8b9cff", label: `Volunteer ${v.name}, ${v.status.toLowerCase()}`,
      title: `${v.name} · volunteer`,
      dot: v.status === "FREE" ? "#3DDC84" : v.status === "STALE" ? "#8A8983" : "#9B76FF",
      details: [
        ...note,
        `${v.status.toLowerCase()} · ${v.travelMode.toLowerCase().replaceAll("_", " ")}`,
        `Bag: ${v.bag.length ? v.bag.map((b) => `${b.quantity} ${plural(b.item.replaceAll("_", " "), b.quantity)}`).join(", ") : "empty"}`,
        ...(v.positionAt ? [`Position ${hm(v.positionAt)}`] : []),
        `${v.assignmentsTonight} ${v.assignmentsTonight === 1 ? "case" : "cases"} tonight`,
      ],
    }];
    });
    const shelters = data.shelters.flatMap((s): MapPin[] => s.active ? [{
      id: s.id, kind: "shelter", lat: s.point.lat, lng: s.point.lng, color: "#8b9cff",
      label: `Shelter ${s.name}, ${s.freeBeds === null ? "beds unknown" : `${s.freeBeds} beds free`}`,
      title: s.name,
      dot: s.freeBeds === null ? "#8A8983" : s.freeBeds === 0 ? "#FF5C4D" : s.freeBeds < 5 ? "#F2B33D" : "#3DDC84",
      details: [
        s.freeBeds === null ? `Beds unknown (capacity ${s.capacity})` : `${s.freeBeds} of ${s.capacity} beds free`,
        `${s.type.toLowerCase()} shelter${s.openingHours ? ` · ${s.openingHours}` : ""}`,
        s.fresh && s.bedsUpdatedAt ? `Beds updated ${hm(s.bedsUpdatedAt)}` : "Bed count unconfirmed",
        ...(s.hasCaretaker ? ["Caretaker can be asked for beds"] : []),
      ],
    }] : []);
    return [...cases, ...vols, ...shelters];
  }, [data, queue, selected, chosen, offered]);
  const firstNormal = queue.findIndex((c) => !isEscalated(c));
  const escalatedCount = firstNormal === -1 ? queue.length : firstNormal;

  return (
    <main className="gm-ops">
      <section className="gm-mapcol" aria-label="Live map">
        <MapView pins={pins} lines={lines} height="100%" label="Live map of cases, volunteers and shelters" shortcuts />
        <p className="gm-legend gm-meta">
          Pins: {levels.map((l) => (
            <span key={l}><i className="gm-swatch" style={{ background: URGENCY_COLOR[l] }} />{l.toLowerCase()} </span>
          ))}
          · Dots: volunteers · Squares: shelters
          {chosen && <> · Lines: <i className="gm-swatch" style={{ background: OFFER_LINE_COLOR.PENDING }} />offered{" "}
            <i className="gm-swatch" style={{ background: OFFER_LINE_COLOR.ACCEPTED }} />accepted{" "}
            <i className="gm-swatch" style={{ background: OFFER_LINE_COLOR.LOST_RACE }} />lost or passed · faded: not notified</>}
        </p>
      </section>
      <aside className="gm-side gm-side-mid">
        <p className="gm-sr" role="status">{announce}</p>
        {polling && <p className="gm-meta" role="status">Live updates paused: refreshing every 10 s</p>}
        {shownError && <p className="gm-error" role="alert">{shownError}</p>}
        {!data && !error && <p className="gm-meta">Loading…</p>}
        <section className="gm-panel gm-block gm-block-queue" aria-labelledby="queue-h">
          <h2 id="queue-h">Queue <span className="gm-meta">({queue.length} open)</span></h2>
          {data && queue.length === 0 && <p className="gm-empty">No open cases.</p>}
          <ol className="gm-list">
            {queue.map((c, i) => (
              <li key={c.id} className="gm-q-wrap">
                {i === 0 && escalatedCount > 0 && <p className="gm-q-head">Pinned: escalated ({escalatedCount})</p>}
                {i === escalatedCount && escalatedCount > 0 && <p className="gm-q-head">By urgency, then age</p>}
                <QueueItem c={c} selected={c.id === selected} />
              </li>
            ))}
          </ol>
        </section>
        {data && <VolunteersPanel volunteers={data.volunteers} />}
      </aside>
      {/* Two panels per column: queue + volunteers in the middle, overview (or the case) + shelters on the right. */}
      <div className="gm-side gm-side-right">
        {selected ? <DetailPanel detail={detail} modelId={status?.modelId} /> : data && <Overview snapshot={data} />}
        {data && <SheltersPanel shelters={data.shelters} />}
      </div>
    </main>
  );
}
