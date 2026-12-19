import type { ScoreBreakdown } from "@garmahat/shared";
import { UrgencyBadge } from "./Badges";

const parts = [
  ["vulnerability", "#c5a3ff"], ["cold", "#75caff"],
  ["exposure", "#ffb45e"], ["waiting", "#63ddbd"],
] as const;
const reasons: Record<string, string> = {
  score: "Level set by the score thresholds.",
  red_flag: "Raised by a red flag in the report.",
  coordinator_override: "Level set by a coordinator.",
  fallback_floor: "Minimum level applied while triage is unavailable.",
};
const thresholds = [[35, "medium"], [55, "high"], [75, "critical"]] as const;

export function Urgency({ breakdown }: { breakdown: ScoreBreakdown | null }) {
  if (!breakdown) return <p className="gm-urgency gm-block gm-block-dark">Scoring after triage…</p>;
  const { score, level, levelReason, redFlags, apparentTemperatureC, weatherObservedAt } = breakdown;
  const updated = weatherObservedAt && new Date(weatherObservedAt).toLocaleTimeString("en-US", {
    hour: "numeric", minute: "2-digit", hour12: true,
  });
  return (
    <section className="gm-urgency gm-block gm-block-dark" aria-labelledby="urgency-h">
      <div className="gm-score-heading">
        <h2 className="gm-label" id="urgency-h">Why this urgency</h2>
        <strong>{score}/100</strong>
        <UrgencyBadge level={level} />
      </div>
      <div className="gm-track">
        <div className="gm-stack" role="img" style={{ width: `${score}%` }}
          aria-label={parts.map(([key]) => `${key} ${breakdown[key]}`).join(", ")}>
          {parts.map(([key, color]) => <span key={key} style={{ flex: breakdown[key], background: color }} />)}
        </div>
        {thresholds.map(([value, name]) => (
          <span className="gm-tick" key={value} style={{ left: `${value}%` }}>{value} <br />{name}</span>
        ))}
      </div>
      <ul className="gm-parts">
        {parts.map(([key, color]) => (
          <li key={key}><i className="gm-swatch" style={{ background: color }} />{key} <strong>{breakdown[key]}</strong></li>
        ))}
      </ul>
      {levelReason && <div>{reasons[levelReason] ?? levelReason}</div>}
      {redFlags.length > 0 && <ul className="gm-chips" aria-label="Red flags">
        {redFlags.map((flag) => <li className="gm-chip" key={flag}>{flag}</li>)}
      </ul>}
      {apparentTemperatureC !== null && <div className="gm-meta">
        Feels like {apparentTemperatureC} °C · Open-Meteo{updated && `, updated ${updated}`}
      </div>}
    </section>
  );
}
