import { useEffect, useRef, useState } from "react";
import { DemoBanner } from "@garmahat/shared";
import type { VolunteerAuth, Session } from "./auth";
import { takeLinkFromUrl } from "./auth";
import type { VolunteerClient } from "./client";
import { ActiveTask } from "./components/ActiveTask";
import { Bag } from "./components/Bag";
import { OfferCard } from "./components/OfferCard";
import { PositionPanel } from "./components/PositionPanel";
import { t } from "./strings";
import type { GeoPoint, PositionSource, TravelMode } from "./types";
import { useVolunteer } from "./useVolunteer";

export interface AppProps {
  auth: VolunteerAuth;
  client: VolunteerClient;
  subscribe?: (cb: () => void) => () => void;
  /** Demo-only: queues a fake offer. Absent in live mode. */
  demoOffer?: () => void;
}

type AuthState = { kind: "checking" } | { kind: "missing" } | { kind: "failed" } | { kind: "ok"; session: Session };

function SignIn({ auth, onDone }: { auth: VolunteerAuth; onDone: (s: Session) => void }) {
  const [state, setState] = useState<AuthState>({ kind: "checking" });
  const [manual, setManual] = useState("");
  const userId = useRef<string | undefined>(undefined);
  const attempt = (token: string) => {
    setState({ kind: "checking" });
    auth.signIn(token, userId.current).then(onDone, () => setState({ kind: "failed" }));
  };
  useEffect(() => {
    const link = takeLinkFromUrl(window.location, (url) => window.history.replaceState(null, "", url));
    if (link) {
      userId.current = link.volunteerId;
      auth.signIn(link.token, link.volunteerId).then(onDone, () => setState({ kind: "failed" }));
      return;
    }
    const resume = auth.restore ? auth.restore() : Promise.resolve(null);
    void resume.catch(() => null).then((s) => { if (s) onDone(s); else setState({ kind: "missing" }); });
  }, [auth, onDone]);
  return (
    <main className="vol-page">
      <h1>{t("signin.title")}</h1>
      {state.kind === "checking" && <p role="status">{t("signin.checking")}</p>}
      {state.kind === "missing" && <p>{t("signin.missing")}</p>}
      {state.kind === "failed" && <p className="gm-error" role="alert">{t("signin.failed")}</p>}
      {state.kind !== "checking" && (
        <form onSubmit={(e) => { e.preventDefault(); if (manual.trim()) attempt(manual.trim()); }}>
          <label className="vol-field">
            <span>{t("signin.manual")}</span>
            <input className="vol-input" value={manual} onChange={(e) => setManual(e.target.value)} autoComplete="one-time-code" />
          </label>
          <button type="submit" className="gm-btn gm-primary vol-big" disabled={!manual.trim()}>{t("signin.submit")}</button>
        </form>
      )}
    </main>
  );
}

const TRAVEL_ICON: Record<TravelMode, string> = { WALKING: "🚶", TWO_WHEELER: "🛵", CAR: "🚗" };

export function App({ auth, client, subscribe, demoOffer }: AppProps) {
  const [session, setSession] = useState<Session | null>(auth.current());
  return (
    <>
      {auth.mocked && <DemoBanner>{t("demo.banner")}</DemoBanner>}
      {session ? <Signed client={client} subscribe={subscribe} demoOffer={auth.mocked ? demoOffer : undefined} /> : <SignIn auth={auth} onDone={setSession} />}
    </>
  );
}

function Signed({ client, subscribe, demoOffer }: Pick<AppProps, "client" | "subscribe" | "demoOffer">) {
  const v = useVolunteer(client, subscribe);
  const [now, setNow] = useState(() => Date.now());
  const [travel, setTravel] = useState<TravelMode | null>(null);
  const [pos, setPos] = useState<{ point: GeoPoint; source: PositionSource } | null>(null);
  useEffect(() => { const i = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(i); }, []);

  if (!v.me) return <main className="vol-page"><p role="status">{v.error ? t("common.error", { message: v.error }) : t("common.loading")}</p></main>;
  const { volunteer, activeCase } = v.me;
  const mode: TravelMode = travel ?? volunteer.travelMode ?? "TWO_WHEELER";
  const onPosition = (p: GeoPoint, source: PositionSource, accuracyM?: number) => {
    setPos({ point: p, source });
    if (volunteer.onDuty) void v.updatePosition(p, source, accuracyM);
  };
  const sorted = [...v.offers].sort((a, b) => Number(["accepted", "passed"].includes(a.status)) - Number(["accepted", "passed"].includes(b.status)));
  return (
    <main className="vol-page">
      <header className="gm-block gm-block-orange vol-sec vol-hero">
        <p className="vol-kicker">{t("app.kicker")}</p>
        <h1>{t("app.hello", { name: volunteer.name })}</h1>
        <p>{t("app.thanks")}</p>
        <p className="vol-signed">{t("app.signedInAs", { name: volunteer.name })}</p>
      </header>
      {v.error && <p className="gm-error" role="alert">{t("common.error", { message: v.error })}</p>}

      <section className={`gm-block vol-sec ${volunteer.onDuty ? "gm-block-green" : "gm-block-dark"}`} aria-labelledby="duty-h">
        <p className="vol-kicker">{t("duty.kicker")}</p>
        <div className="vol-row">
          <h2 id="duty-h">{volunteer.onDuty ? t("duty.on") : t("duty.off")}</h2>
          <button type="button" role="switch" aria-checked={volunteer.onDuty} aria-label={t("duty.toggle")}
            className={`vol-switch${volunteer.onDuty ? " vol-switch-on" : ""}`}
            onClick={() => void v.setDuty(!volunteer.onDuty, pos?.point, mode)}><span /></button>
        </div>
        <p className="vol-help">{t("duty.help")}</p>
        <p className="vol-kicker" id="travel-h">{t("travel.label")}</p>
        {/* Buttons, not a dropdown: one tap, and the mode can change while on duty. */}
        <div className="vol-seg vol-seg-3" role="radiogroup" aria-labelledby="travel-h">
          {(["WALKING", "TWO_WHEELER", "CAR"] as const).map((m) => (
            <button key={m} type="button" role="radio" aria-checked={mode === m}
              className={`gm-btn vol-big vol-travel${mode === m ? " gm-primary" : ""}`}
              onClick={() => { setTravel(m); if (volunteer.onDuty && m !== volunteer.travelMode) void v.setDuty(true, undefined, m); }}>
              <span aria-hidden="true" className="vol-travel-icon">{TRAVEL_ICON[m]}</span>{t(`travel.${m}`)}
            </button>
          ))}
        </div>
      </section>

      {v.doneRef && !activeCase && (
        <p className="vol-result vol-result-accepted" role="status">{t("task.done", { ref: v.doneRef })} <button type="button" className="gm-btn" onClick={v.clearDone}>{t("offer.dismiss")}</button></p>
      )}

      {activeCase ? (
        <ActiveTask task={activeCase} bag={volunteer.bag} onReached={() => void v.markReached(activeCase.caseId)}
          onRelease={() => void v.release(activeCase.caseId)}
          onSave={(codes, extra) => void v.recordOutcome(activeCase.caseId, activeCase.caseRef, codes, extra)} />
      ) : (
        <section className="vol-offers" aria-labelledby="offers-h">
          <p className="vol-kicker">{t("offers.kicker")}</p>
          <h2 id="offers-h">{t("offers.title")}</h2>
          {sorted.length === 0 && <p className="gm-meta">{t(volunteer.onDuty ? "offers.none" : "offers.offDuty")}</p>}
          {sorted.map((o) => (
            <OfferCard key={o.offer.offerId} ui={o} now={now}
              onRespond={(accept, reason) => void v.respond(o.offer.offerId, accept, reason)} onDismiss={() => v.dismiss(o.offer.offerId)} />
          ))}
          {demoOffer && volunteer.onDuty && (
            <p><button type="button" className="gm-btn vol-big" onClick={demoOffer}>{t("demo.sendOffer")}</button><span className="gm-meta"> {t("demo.script")}</span></p>
          )}
        </section>
      )}

      <Bag bag={volunteer.bag} />
      <PositionPanel volunteer={volunteer} pending={pos} onPosition={onPosition} />
    </main>
  );
}
