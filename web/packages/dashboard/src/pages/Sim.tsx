import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { PhoneSim, SimBanner, clearMedia, type SimPhone } from "@garmahat/shared";
import { simClient } from "../client";
import { clearAll } from "../mocks/store";

function usePhones() {
  const [phones, setPhones] = useState<SimPhone[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    simClient.simPhones().then(setPhones).catch((e: unknown) => setError(String(e)));
  }, []);
  return { phones, error };
}

export function SimPage() {
  const { phones, error } = usePhones();
  const [epoch, setEpoch] = useState(0);
  // v0 mock: the first five phones are shown; "Spare reporter" is available at /sim/phone/sim-spare.
  const shown = phones?.slice(0, 5) ?? [];
  return (
    <>
      <SimBanner />
      <main className="gm-page">
        <div className="gm-toolbar">
          <h1>Phone simulator</h1>
          <button type="button" className="gm-btn" onClick={() => { clearAll(); clearMedia(); setEpoch((e) => e + 1); }}>
            Clear chats
          </button>
        </div>
        {error && <p className="gm-error" role="alert">{error}</p>}
        {!phones && !error && <p className="gm-meta">Loading phones…</p>}
        <div className="gm-grid">
          {shown.map((p) => <PhoneSim key={`${p.id}-${epoch}`} client={simClient} phone={p} />)}
        </div>
      </main>
    </>
  );
}

export function SimPhonePage() {
  const { id } = useParams();
  const { phones, error } = usePhones();
  const phone = phones?.find((p) => p.id === id);
  return (
    <>
      <SimBanner />
      <main className="gm-page">
        <p><Link to="/sim">← All phones</Link></p>
        {error && <p className="gm-error" role="alert">{error}</p>}
        {phones && !phone && <p className="gm-error">Unknown phone “{id}”.</p>}
        {phone && <PhoneSim client={simClient} phone={phone} fullScreen />}
      </main>
    </>
  );
}
