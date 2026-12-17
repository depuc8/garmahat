import { NavLink, Outlet } from "react-router-dom";
import type { SystemStatus } from "@garmahat/shared";
import { useAlerts, useMuted, useSystemStatus } from "../hooks";

export const STUB_MODEL_ID = "stub-llm/1.0";

export function StatusChips({ status }: { status: SystemStatus | null }) {
  if (!status) return <span className="gm-meta">Loading status…</span>;
  const simulated = status.testingMode || status.whatsappChannel.toUpperCase().includes("SIM");
  return (
    <ul className="gm-chips" aria-label="System status">
      {simulated && <li className="gm-chip gm-chip-warn">Simulated phones</li>}
      {status.modelId === STUB_MODEL_ID && <li className="gm-chip gm-chip-warn">AI triage: stub (Bedrock access pending)</li>}
    </ul>
  );
}

export function TimersBanner({ scale }: { scale: number | undefined }) {
  if (scale === undefined || scale === 1) return null;
  return <div className="gm-timers" role="status">Timers ×{scale}</div>;
}

export function Layout() {
  const status = useSystemStatus();
  const [muted, toggleMute] = useMuted();
  const alerts = useAlerts(muted);
  return (
    <>
      <TimersBanner scale={status.data?.timerScale} />
      <header className="gm-header">
        <strong className="gm-brand">Garmahat</strong>
        <nav aria-label="Main">
          <NavLink to="/" end>Operations</NavLink>
          <NavLink to="/sim">Phone simulator</NavLink>
        </nav>
        <StatusChips status={status.data} />
        {status.error && <span className="gm-error" role="alert">{status.error}</span>}
        <button type="button" className="gm-btn gm-mute" aria-pressed={muted} onClick={toggleMute}>
          {muted ? "🔇 Sound muted" : "🔔 Escalation sound on"}
        </button>
      </header>
      <div className="gm-alerts" role="log" aria-label="Alerts" aria-live="polite">
        {alerts.slice(0, 2).map((a) => <p key={a.id} className={`gm-alert gm-alert-${a.kind.toLowerCase()}`}>⚠ {a.message}</p>)}
      </div>
      <Outlet />
    </>
  );
}
