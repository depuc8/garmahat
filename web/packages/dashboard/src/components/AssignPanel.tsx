import { useEffect, useId, useState, type FormEvent } from "react";
import type { Case, Volunteer } from "@garmahat/shared";
import { dashClient } from "../client";

const channels: Record<Volunteer["channel"], string> = {
  WHATSAPP: "Simulated phone",
  WEB: "Web view",
  BOTH: "Simulated phone / Web view",
};

const statuses: Record<Volunteer["status"], string> = {
  FREE: "Free",
  BUSY: "Busy",
  STALE: "Free (location stale)",
  OFF_DUTY: "Off duty",
};

const available = (v: Volunteer) => v.onDuty && (v.status === "FREE" || v.status === "STALE");
const MAX_REASON_LENGTH = 200;

export function AssignPanel({ caseId, cityId, onAssigned }: {
  caseId: string;
  cityId: string;
  onAssigned: (c: Case) => void;
}) {
  const headingId = useId();
  const volunteerInputId = useId();
  const reasonInputId = useId();
  const [volunteers, setVolunteers] = useState<Volunteer[] | null>(null);
  const [volunteerId, setVolunteerId] = useState("");
  const [reason, setReason] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    void dashClient.volunteers(cityId, true).then(
      (list) => { if (live) setVolunteers(list); },
      (e: unknown) => {
        if (!live) return;
        setError(e instanceof Error ? e.message : "Could not load volunteers.");
      },
    );
    return () => { live = false; };
  }, [cityId]);

  const trimmedReason = reason.trim();
  const hasAvailableVolunteer = volunteers?.some(available);
  const canAssign = volunteers?.some((v) => v.id === volunteerId && available(v))
    && trimmedReason.length > 0 && reason.length <= MAX_REASON_LENGTH;

  async function assign(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending || !canAssign) return;
    setPending(true);
    setError(null);
    try {
      const updated = await dashClient.assignCase(caseId, volunteerId, trimmedReason);
      if (!updated) throw new Error("Could not assign the case.");
      onAssigned(updated);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not assign the case.");
    } finally {
      setPending(false);
    }
  }

  return (
    <section className="gm-panel gm-block gm-block-purple" aria-labelledby={headingId}>
      <h2 id={headingId}>Assign manually</h2>
      <form className="gm-buttons" onSubmit={assign}>
        <label className="gm-label" htmlFor={volunteerInputId}>Volunteer</label>
        <select id={volunteerInputId} className="gm-input" value={volunteerId} required
          disabled={pending || !volunteers} onChange={(e) => setVolunteerId(e.target.value)}>
          <option value="">
            {volunteers ? (hasAvailableVolunteer ? "Choose an on-duty volunteer" : "No volunteers available")
              : error ? "Could not load volunteers" : "Loading volunteers…"}
          </option>
          {volunteers?.map((v) => (
            <option key={v.id} value={v.id} disabled={!available(v)}>
              {v.name} · {statuses[v.status]} · {channels[v.channel]}
            </option>
          ))}
        </select>
        <label className="gm-label" htmlFor={reasonInputId}>Reason</label>
        <input id={reasonInputId} className="gm-input" type="text" value={reason} required
          maxLength={MAX_REASON_LENGTH} placeholder="Why this volunteer? (shown in the timeline)"
          disabled={pending} onChange={(e) => setReason(e.target.value)} />
        <button type="submit" className="gm-btn gm-primary" disabled={pending || !canAssign}>Assign</button>
        {error && <p className="gm-error" role="alert">{error}</p>}
      </form>
    </section>
  );
}
