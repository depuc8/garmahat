import { useEffect, useRef, useState } from "react";
import { MapView } from "@garmahat/shared";
import { insidePatna, shouldSendFix } from "../position";
import { t } from "../strings";
import type { GeoPoint, PositionSource, Volunteer } from "../types";

type Mode = "pin" | "live";
type LiveState = "idle" | "active" | "denied" | "outside";

export function PositionPanel({ volunteer, pending, onPosition }: {
  volunteer: Volunteer; pending: { point: GeoPoint; source: PositionSource } | null; onPosition: (p: GeoPoint, source: PositionSource, accuracyM?: number) => void;
}) {
  const [mode, setMode] = useState<Mode>("pin");
  const [live, setLive] = useState<LiveState>("idle");
  const watch = useRef<number | null>(null);
  const lastSent = useRef<number | null>(null);
  const cb = useRef(onPosition);
  useEffect(() => { cb.current = onPosition; });

  const stop = () => { if (watch.current !== null) navigator.geolocation.clearWatch(watch.current); watch.current = null; setLive("idle"); };
  useEffect(() => () => { if (watch.current !== null) navigator.geolocation.clearWatch(watch.current); }, []);
  // Switching back to the pin turns live sharing off.
  useEffect(() => { if (mode === "pin" && watch.current !== null) stop(); }, [mode]);

  /** Only called from a button tap, so the browser permission prompt is always user-started. */
  const start = () => {
    if (!navigator.geolocation) { setLive("denied"); return; }
    setLive("active");
    watch.current = navigator.geolocation.watchPosition(
      (pos) => {
        const p = { lat: pos.coords.latitude, lng: pos.coords.longitude };
        if (!insidePatna(p)) { setLive("outside"); return; }
        setLive("active");
        const now = Date.now();
        if (shouldSendFix(lastSent.current, now)) { lastSent.current = now; cb.current(p, "GPS", pos.coords.accuracy); }
      },
      () => { stop(); setLive("denied"); },
      { enableHighAccuracy: true, maximumAge: 15_000 },
    );
  };

  const shown = pending?.point ?? volunteer.position;
  return (
    <section className="gm-block gm-block-dark vol-sec" aria-labelledby="pos-h">
      <p className="vol-kicker">{t("pos.kicker")}</p>
      <h2 id="pos-h">{t("pos.title")}</h2>
      <div className="vol-seg" role="radiogroup" aria-label={t("pos.title")}>
        {(["pin", "live"] as const).map((m) => (
          <button key={m} type="button" role="radio" aria-checked={mode === m} className={`gm-btn vol-big${mode === m ? " gm-primary" : ""}`} onClick={() => setMode(m)}>
            {t(m === "pin" ? "pos.pin" : "pos.live")}
          </button>
        ))}
      </div>
      {mode === "pin" ? (
        <>
          <p className="gm-meta">{t("pos.pinHelp")}</p>
          <MapView onPick={(p) => onPosition(p, "MAP_PIN")} marker={shown ?? undefined} height={200} label={t("pos.title")} />
        </>
      ) : (
        <>
          <p className="gm-meta">{t("pos.liveHelp")}</p>
          {live === "active"
            ? <button type="button" className="gm-btn vol-big" onClick={stop}>{t("pos.liveStop")}</button>
            : <button type="button" className="gm-btn gm-primary vol-big" onClick={start}>{t("pos.liveStart")}</button>}
          <p className="gm-meta" role="status">
            {live === "active" && t("pos.liveActive")}
            {live === "denied" && t("pos.liveDenied")}
            {live === "outside" && t("pos.liveOutside")}
          </p>
        </>
      )}
      <p className="gm-meta">
        {shown
          ? t("pos.set", { lat: shown.lat.toFixed(4), lng: shown.lng.toFixed(4), source: t(`pos.src.${pending?.source ?? volunteer.positionSource ?? "MAP_PIN"}`) })
          : t("pos.none")}
      </p>
    </section>
  );
}
