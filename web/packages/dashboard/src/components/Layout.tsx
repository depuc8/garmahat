import { NavLink, Outlet } from "react-router-dom";
import { statusChips, timersLabel, type SystemStatus } from "@garmahat/shared";
import { useAlerts, useSound, useSystemStatus } from "../hooks";
import { dashMocked } from "../client";

export interface LayoutContext { status: SystemStatus | null; soundOn: boolean }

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

export function Layout() {
  const status = useSystemStatus();
  const [soundOn, toggleSound] = useSound();
  const alerts = useAlerts();
  const ctx: LayoutContext = { status: status.data, soundOn };
  return (
    <div className="gm-shell">
      <TimersBanner scale={status.data?.timerScale} />
      <header className="gm-header">
        <strong className="gm-brand">Garmahat</strong>
        <nav aria-label="Main">
          <NavLink to="/" end>Operations</NavLink>
          <a href="/sim" target="_blank" rel="noopener">Phone simulator ↗</a>
        </nav>
        <StatusChips status={status.data} />
        {dashMocked && <span className="gm-chip gm-chip-warn" role="note">Sample data: live dashboard API not deployed yet</span>}
        {status.error && <span className="gm-error" role="alert">{status.error}</span>}
        <button type="button" className="gm-btn gm-mute" aria-pressed={soundOn} onClick={toggleSound}>
          {soundOn ? "🔔 Escalation sound on" : "🔇 Escalation sound off"}
        </button>
      </header>
      <div className="gm-alerts" role="log" aria-label="Alerts" aria-live="polite">
        {alerts.slice(0, 1).map((a) => <p key={a.id} className={`gm-alert gm-alert-${a.kind.toLowerCase()}`}>⚠ {a.message}</p>)}
      </div>
      <Outlet context={ctx} />
    </div>
  );
}
