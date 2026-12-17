import { useEffect, useRef, useState, type FormEvent } from "react";
import { DemoBanner, MapView } from "@garmahat/shared";
import { ApiError, type ReportApi } from "./api";
import { isFinal, statusKey } from "./status";
import { locale, t, type StringKey } from "./strings";
import type { CreateReportResponse, StatusResponse } from "./types";
import { MAX_TEXT, buildRequest, validateForm, type FormErrors, type FormValues } from "./validation";

export interface AppProps { api: ReportApi; mocked: boolean; messageUsUrl?: string; pollMs?: number }

const statusHash = (token: string) => `#/status/${encodeURIComponent(token)}`;
const tokenFromHash = (hash: string): string | null => /^#\/status\/([^/]+)$/.exec(hash)?.[1] ?? null;

export function App({ api, mocked, messageUsUrl = "", pollMs = 15_000 }: AppProps) {
  const [hash, setHash] = useState(window.location.hash);
  const [receipt, setReceipt] = useState<CreateReportResponse | null>(null);
  useEffect(() => {
    const on = () => setHash(window.location.hash);
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  const token = tokenFromHash(hash);
  return (
    <>
      {mocked && <DemoBanner>{t("demo.banner")}</DemoBanner>}
      <main className="rep-page">
        <h1>{t("app.title")}</h1>
        <p className="rep-emergency" role="note">{t("emergency")}</p>
        {token
          ? <StatusPage api={api} token={token} receipt={receipt?.statusToken === token ? receipt : null} pollMs={pollMs}
              onBack={() => { window.location.hash = ""; }} />
          : <ReportForm api={api} messageUsUrl={messageUsUrl} onDone={(r) => { setReceipt(r); window.location.hash = statusHash(r.statusToken); }} />}
      </main>
    </>
  );
}

/** A wa.me link to the fake test range (+91 00000 0xxxx) leads nowhere, so it is not shown. */
export function isRealWhatsAppLink(url: string): boolean {
  return url.startsWith("https://wa.me/") && !url.startsWith("https://wa.me/9100000");
}

function MessageUs({ url }: { url: string }) {
  const [shown, setShown] = useState(false);
  if (url) return <a className="rep-btn rep-link" href={url} target="_blank" rel="noreferrer">{t("msg.instead")}</a>;
  return (
    <div>
      <button type="button" className="rep-btn" aria-expanded={shown} onClick={() => setShown((s) => !s)}>{t("msg.instead")}</button>
      {shown && <p className="gm-meta" role="status">{t("msg.placeholder")}</p>}
    </div>
  );
}

function FieldError({ id, code }: { id: string; code?: string }) {
  if (!code) return null;
  return <p id={id} className="gm-error rep-error" role="alert">{t(`err.${code}` as StringKey, { max: MAX_TEXT })}</p>;
}

export function ReportForm({ api, messageUsUrl, onDone }: { api: ReportApi; messageUsUrl: string; onDone: (r: CreateReportResponse) => void }) {
  const [v, setV] = useState<FormValues>({ pin: null, text: "", consent: false, phone: "" });
  const [errors, setErrors] = useState<FormErrors>({});
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<"generic" | "rate" | null>(null);
  // One id per form session: a retry after a dropped connection is the same report, not a second one.
  const requestId = useRef(crypto.randomUUID());
  const set = (p: Partial<FormValues>) => setV((s) => ({ ...s, ...p }));

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const found = validateForm(v);
    setErrors(found);
    if (Object.keys(found).length > 0) return;
    setBusy(true);
    setFailed(null);
    try { onDone(await api.createReport(buildRequest(v, requestId.current, locale))); }
    catch (err) { setFailed(err instanceof ApiError && err.status === 429 ? "rate" : "generic"); setBusy(false); }
  };

  return (
    <form onSubmit={(e) => void submit(e)} noValidate className="rep-form">
      <fieldset className="rep-card">
        <legend>{t("step.pin")}</legend>
        <p className="gm-meta" id="pin-help">{t("step.pin.help")}</p>
        <MapView onPick={(p) => { set({ pin: p }); setErrors((x) => ({ ...x, pin: undefined })); }} marker={v.pin ?? undefined} height={260} label={t("step.pin")} />
        <p className="gm-meta" role="status">{v.pin ? t("pin.chosen", { lat: v.pin.lat.toFixed(4), lng: v.pin.lng.toFixed(4) }) : t("pin.none")}</p>
        <FieldError id="pin-err" code={errors.pin} />
      </fieldset>

      <div className="rep-card">
        <label htmlFor="rep-text" className="rep-label">{t("step.text")}</label>
        <p className="gm-meta" id="text-help">{t("step.text.help")}</p>
        <textarea id="rep-text" className="rep-input" rows={4} value={v.text} onChange={(e) => set({ text: e.target.value })}
          aria-describedby={`text-help${errors.text ? " text-err" : ""}`} aria-invalid={!!errors.text} />
        <p className="gm-meta">{t("text.count", { n: v.text.length, max: MAX_TEXT })}</p>
        <FieldError id="text-err" code={errors.text} />
      </div>

      <fieldset className="rep-card">
        <legend>{t("step.contact")}</legend>
        <label className="rep-check">
          <input type="checkbox" checked={v.consent} onChange={(e) => set({ consent: e.target.checked })} aria-describedby="consent-help" />
          <span>{t("contact.consent")}</span>
        </label>
        <p className="gm-meta" id="consent-help">{t("contact.consent.help")}</p>
        {v.consent && (
          <>
            <label htmlFor="rep-phone" className="rep-label">{t("contact.phone")}</label>
            <input id="rep-phone" className="rep-input" type="tel" inputMode="tel" autoComplete="tel" value={v.phone}
              onChange={(e) => set({ phone: e.target.value })} aria-invalid={!!errors.phone} aria-describedby={errors.phone ? "phone-err" : undefined} />
            <FieldError id="phone-err" code={errors.phone} />
          </>
        )}
        <p className="gm-meta">{t("contact.nophoto")}</p>
      </fieldset>

      {failed && <p className="gm-error rep-error" role="alert">{t(failed === "rate" ? "err.rate" : "err.submit")}</p>}
      <button type="submit" className="rep-btn rep-primary" disabled={busy}>{busy ? t("sending") : t("submit")}</button>
      <MessageUs url={messageUsUrl} />
    </form>
  );
}

export function StatusPage({ api, token, receipt, pollMs, onBack }: {
  api: ReportApi; token: string; receipt: CreateReportResponse | null; pollMs: number; onBack: () => void;
}) {
  const [status, setStatus] = useState<StatusResponse | null>(null);
  const [state, setState] = useState<"loading" | "ok" | "notFound" | "error">("loading");
  const [answer, setAnswer] = useState("");
  const [note, setNote] = useState<"answered" | "cancelled" | "late" | null>(null);
  const [tick, setTick] = useState(0);
  const final = status ? isFinal(status.stateLabel) : false;

  useEffect(() => {
    let live = true;
    api.getStatus(token).then(
      (s) => { if (live) { setStatus(s); setState("ok"); } },
      (e) => { if (live) setState(e instanceof ApiError && e.status === 404 ? "notFound" : "error"); },
    );
    return () => { live = false; };
  }, [api, token, tick]);
  // Poll every 15 s until the case is over; a failed check is retried on the next beat.
  useEffect(() => {
    if (final || state === "notFound") return;
    const i = setInterval(() => setTick((n) => n + 1), pollMs);
    return () => clearInterval(i);
  }, [final, state, pollMs]);

  const words = status ? statusKey(status.stateLabel) : null;
  const sendAnswer = async (e: FormEvent) => {
    e.preventDefault();
    if (!status?.question || !answer.trim()) return;
    try { await api.answer(token, status.question, answer.trim()); setNote("answered"); setAnswer(""); setTick((n) => n + 1); } catch { setState("error"); }
  };
  const cancel = async () => {
    try { setNote((await api.cancel(token)) ? "cancelled" : "late"); setTick((n) => n + 1); } catch { setState("error"); }
  };

  return (
    <section className="rep-card" aria-labelledby="st-h" aria-live="polite">
      <h2 id="st-h">{t("status.title")}</h2>
      {receipt && (
        <div className="rep-receipt">
          <p><strong>{t("done.title")}</strong> · {t("done.ref", { ref: receipt.caseRef })}</p>
          {isRealWhatsAppLink(receipt.whatsappLink) && (
            <a className="rep-btn rep-link" href={receipt.whatsappLink} target="_blank" rel="noreferrer">{t("done.wa")}</a>
          )}
        </div>
      )}
      {state === "loading" && <p>{t("status.loading")}</p>}
      {state === "notFound" && <p className="gm-error" role="alert">{t("status.notFound")}</p>}
      {state === "error" && <p className="gm-error" role="alert">{t("status.error")}</p>}
      {status && state !== "notFound" && (
        <>
          <p className="gm-meta">{t("status.ref", { ref: status.caseRef })}</p>
          <p className="rep-state">{words ? t(words) : status.stateLabel}</p>
          {status.etaMinutes !== undefined && !final && <p>{t("status.eta", { n: status.etaMinutes })}</p>}
          {status.outcomeText && <p>{status.outcomeText}</p>}
          {status.question && !final && (
            <form onSubmit={(e) => void sendAnswer(e)}>
              <p><strong>{status.question}</strong></p>
              <label htmlFor="rep-answer" className="rep-label">{t("answer.label")}</label>
              <input id="rep-answer" className="rep-input" value={answer} onChange={(e) => setAnswer(e.target.value)} maxLength={500} />
              <button type="submit" className="rep-btn rep-primary" disabled={!answer.trim()}>{t("answer.send")}</button>
            </form>
          )}
          {note === "answered" && <p role="status">{t("answer.sent")}</p>}
          {note === "cancelled" && <p role="status">{t("cancel.done")}</p>}
          {note === "late" && <p role="status">{t("cancel.late")}</p>}
          {!final && <button type="button" className="rep-btn" onClick={() => void cancel()}>{t("cancel.button")}</button>}
        </>
      )}
      <button type="button" className="rep-btn" onClick={onBack}>{t("back")}</button>
    </section>
  );
}
