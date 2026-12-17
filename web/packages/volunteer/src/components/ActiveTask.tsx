import { useState } from "react";
import { MapView } from "@garmahat/shared";
import { OUTCOME_CODES, itemsToGive, toggleOutcome } from "../format";
import { t } from "../strings";
import type { ItemQty, OutcomeCode, VolunteerCaseView } from "../types";

export function ActiveTask({ task, bag, onReached, onSave, onRelease }: {
  task: VolunteerCaseView; bag: ItemQty[]; onReached: () => void; onRelease: () => void;
  onSave: (codes: OutcomeCode[], extra: { itemsGiven?: ItemQty[]; shelterId?: string; note?: string }) => void;
}) {
  const [codes, setCodes] = useState<OutcomeCode[]>([]);
  const [note, setNote] = useState("");
  const onSite = task.state === "ON_SITE";
  const save = () => {
    const extra: { itemsGiven?: ItemQty[]; shelterId?: string; note?: string } = {};
    if (codes.includes("ITEMS_GIVEN")) extra.itemsGiven = itemsToGive(task.needs, bag);
    if (codes.includes("TAKEN_TO_SHELTER") && task.recommendedShelter) extra.shelterId = task.recommendedShelter.id;
    if (note.trim()) extra.note = note.trim();
    onSave(codes, extra);
  };
  return (
    <section className="vol-card" aria-labelledby="task-h">
      <header className="vol-row">
        <h2 id="task-h">{t("task.title")} · {task.caseRef}</h2>
        <span className="gm-chip">{t(onSite ? "task.state.ON_SITE" : "task.state.ASSIGNED")}</span>
      </header>
      <p><strong>{task.landmark}</strong></p>
      <p>{task.summary}</p>
      <MapView marker={task.point} height={140} label={task.landmark ?? "Task location"} />
      <p><a className="gm-btn vol-big vol-link" href={task.directionsUrl} target="_blank" rel="noreferrer">{t("task.directions")}</a></p>
      {!onSite ? (
        <button type="button" className="gm-btn gm-primary vol-big" onClick={onReached}>{t("task.reached")}</button>
      ) : (
        <fieldset className="vol-fieldset">
          <legend>{t("task.outcome")}</legend>
          <p className="gm-meta">{t("task.outcome.hint")}</p>
          {task.recommendedShelter && <p className="gm-meta">{t("task.shelter", { name: task.recommendedShelter.name })}</p>}
          <div className="vol-outcomes">
            {OUTCOME_CODES.map((c) => (
              <button key={c} type="button" className={`gm-btn vol-big${codes.includes(c) ? " gm-primary" : ""}`} aria-pressed={codes.includes(c)}
                onClick={() => setCodes((s) => toggleOutcome(s, c))}>{t(`outcome.${c}`)}</button>
            ))}
          </div>
          <label className="vol-field">
            <span className="gm-meta">{t("task.note")}</span>
            <textarea className="vol-input" maxLength={280} rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
          </label>
          <button type="button" className="gm-btn gm-primary vol-big" disabled={codes.length === 0} onClick={save}>{t("task.save")}</button>
        </fieldset>
      )}
      <button type="button" className="gm-btn vol-big" onClick={onRelease}>{t("task.release")}</button>
    </section>
  );
}
