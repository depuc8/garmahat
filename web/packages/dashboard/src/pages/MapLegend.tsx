import { URGENCY_COLOR } from "@garmahat/shared";
import { useState } from "react";
import { OFFER_LINE_COLOR } from "./offerOverlay";

// Pin colours shared with Operations, so the legend can never drift from the map.
export const VOLUNTEER_PIN = { FREE: "#4fd18b", BUSY: "#8b9cff", STALE: "#6b7280" } as const;
export const SHELTER_PIN = "#8b9cff";
const LEVELS = ["CRITICAL", "HIGH", "MEDIUM", "LOW"] as const;
const KEY = "gm.legend.open";

function Item({ shape, color, children, dashed }: { shape: "case" | "volunteer" | "shelter" | "line"; color: string; children: string; dashed?: boolean }) {
  const style = shape === "line"
    ? { borderTopColor: color, borderTopStyle: dashed ? "dashed" as const : "solid" as const }
    : { background: color };
  return <li><i className={`gm-key gm-key-${shape}`} style={style} aria-hidden="true" />{children}</li>;
}

/** Floating map key. It fades out on the zoomed-out globe (MapView sets data-far) and can be folded away. */
export function MapLegend({ showLines }: { showLines: boolean }) {
  const [open, setOpen] = useState(() => {
    try { return localStorage.getItem(KEY) !== "0"; } catch { return true; }
  });
  const toggle = () => setOpen((o) => {
    try { localStorage.setItem(KEY, o ? "0" : "1"); } catch { /* private mode */ }
    return !o;
  });
  return (
    <section className="gm-maplegend" aria-label="Map legend" data-open={open || undefined}>
      <button type="button" className="gm-maplegend-head" aria-expanded={open} onClick={toggle}>
        Legend<span aria-hidden="true">{open ? "–" : "+"}</span>
      </button>
      {open && (
        <div className="gm-maplegend-body">
          <h3>Cases · urgency</h3>
          <ul>{LEVELS.map((l) => <Item key={l} shape="case" color={URGENCY_COLOR[l]}>{l.toLowerCase()}</Item>)}</ul>
          <h3>Volunteers</h3>
          <ul>
            <Item shape="volunteer" color={VOLUNTEER_PIN.FREE}>free</Item>
            <Item shape="volunteer" color={VOLUNTEER_PIN.BUSY}>on a case</Item>
            <Item shape="volunteer" color={VOLUNTEER_PIN.STALE}>no recent position</Item>
          </ul>
          <h3>Places</h3>
          <ul><Item shape="shelter" color={SHELTER_PIN}>night shelter</Item></ul>
          {showLines && <>
            <h3>Offers for this case</h3>
            <ul>
              <Item shape="line" color={OFFER_LINE_COLOR.PENDING} dashed>offered</Item>
              <Item shape="line" color={OFFER_LINE_COLOR.ACCEPTED}>accepted</Item>
              <Item shape="line" color={OFFER_LINE_COLOR.LOST_RACE} dashed>lost or passed</Item>
              <li className="gm-key-note">faded dot: not notified</li>
            </ul>
          </>}
        </div>
      )}
    </section>
  );
}
