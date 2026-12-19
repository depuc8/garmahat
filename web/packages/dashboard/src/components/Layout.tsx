import { Brand } from "./Brand";
import { useCallback, useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useOutletContext } from "react-router-dom";
import { AUTH_ERROR_TEXT, isAuthError, statusChips, timersLabel, type SystemStatus } from "@garmahat/shared";
import { useAlerts, useSound, useSystemStatus } from "../hooks";
import { dashMocked } from "../client";
import { signOutStaff, type StaffSession } from "./SignIn";

export interface LayoutContext { status: SystemStatus | null; soundOn: boolean; reportAuthError?: (on: boolean) => void }

export function AuthErrorBanner() {
  return (
    <div className="gm-error gm-auth-banner" role="alert">
      <span>{AUTH_ERROR_TEXT}</span>{" "}
      <button type="button" className="gm-btn" onClick={() => void signOutStaff()}>Sign out and sign in again</button>
    </div>
  );
}

/**
 * Shows a load error inline, except an auth error: that is reported to the Layout, which renders one banner for the page.
 * Returns the text to show inline (null when there is none or it went to the banner).
 */
export function useInlineError(error: string | null): string | null {
  const ctx = useOutletContext<LayoutContext | null>();
  const report = ctx?.reportAuthError;
  const auth = error !== null && isAuthError(error);
  useEffect(() => {
    if (!auth || !report) return;
    report(true);
    return () => report(false);
  }, [auth, report]);
  return auth && report ? null : error;
}

export function StatusChips({ status }: { status: SystemStatus | null }) {
  if (!status) return <span className="gm-meta">Loading status…</span>;
  return (
    <ul className="gm-chips" aria-label="System status">
      {statusChips(status).map((c) => <li key={c.id} className="gm-chip gm-chip-warn">{c.text}</li>)}
    </ul>
  );
}

export function TimersBanner({ scale }: { scale: number | undefined }) {
  const label = timersLabel(scale);
  return label ? <div className="gm-timers" role="status">{label}</div> : null;
}

export function Layout({ session }: { session?: StaffSession }) {
  const status = useSystemStatus();
  const [soundOn, toggleSound] = useSound();
  const alerts = useAlerts();
  const [pageAuth, setPageAuth] = useState(0);
  const reportAuthError = useCallback((on: boolean) => setPageAuth((n) => Math.max(0, n + (on ? 1 : -1))), []);
  const statusAuth = status.error !== null && isAuthError(status.error);
  const ctx: LayoutContext = { status: status.data, soundOn, reportAuthError };
  const menu = useRef<HTMLDetailsElement>(null);
  const closeMenu = useCallback(() => menu.current?.removeAttribute("open"), []);
  return (
    <div className="gm-shell">
      {(statusAuth || pageAuth > 0) && <AuthErrorBanner />}
      <TimersBanner scale={status.data?.timerScale} />
      <header className="gm-header">
        <Brand />
        <nav aria-label="Main">
          <details className="gm-menu" ref={menu}>
            <summary>Operations <span aria-hidden="true">▾</span></summary>
            <div className="gm-menu-pop">
              <NavLink to="/" end onClick={closeMenu}>Operations</NavLink>
              <a href="/sim" target="_blank" rel="noopener" onClick={closeMenu}>Phone simulator ↗</a>
              <StatusChips status={status.data} />
            </div>
          </details>
        </nav>
        {dashMocked && <span className="gm-chip gm-chip-warn" role="note">Sample data: live dashboard API not deployed yet</span>}
        {status.error && !statusAuth && <span className="gm-error" role="alert">{status.error}</span>}
        <div className="gm-header-actions">
          <button type="button" className="gm-btn gm-mute" aria-pressed={soundOn} onClick={toggleSound}>
            {soundOn ? "🔔 Escalation sound on" : "🔇 Escalation sound off"}
          </button>
          {session && <>
            <span className="gm-meta">Signed in as {session.user}</span>
            <button type="button" className="gm-btn" onClick={session.signOut}>Sign out</button>
          </>}
        </div>
      </header>
      <div className="gm-alerts" role="log" aria-label="Alerts" aria-live="polite">
        {alerts.slice(0, 1).map((a) => <p key={a.id} className={`gm-alert gm-alert-${a.kind.toLowerCase()}`}>⚠ {a.message}</p>)}
      </div>
      <Outlet context={ctx} />
    </div>
  );
}
