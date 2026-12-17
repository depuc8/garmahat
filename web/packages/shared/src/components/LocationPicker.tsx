import { useState } from "react";
import { MapView } from "./MapView";

export function LocationPicker({ onSend, onCancel }: {
  onSend: (p: { lat: number; lng: number }) => void; onCancel: () => void;
}) {
  const [pick, setPick] = useState<{ lat: number; lng: number } | null>(null);
  return (
    <div className="gm-modal" role="dialog" aria-label="Pick a location in Patna">
      <p className="gm-meta">Tap the map to drop a pin (Patna only).</p>
      <MapView onPick={setPick} marker={pick ?? undefined} height={220} label="Location picker" />
      <div className="gm-row-actions">
        <button type="button" className="gm-btn" onClick={onCancel}>Cancel</button>
        <button type="button" className="gm-btn gm-primary" disabled={!pick} onClick={() => pick && onSend(pick)}>
          Send location
        </button>
      </div>
    </div>
  );
}
