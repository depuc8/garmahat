import { Brand } from "../components/Brand";
import { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { PhoneSim, SimBanner, clearMedia, type SimClient, type SimPhone } from "@garmahat/shared";
import { liveConfig, simClient as defaultClient } from "../client";
import { clearAll } from "../mocks/store";
import type { StaffSession } from "../components/SignIn";

function phoneRank({ id, role }: SimPhone) {
  if (id === "riya" || id === "sim-riya") return 0;
  if (role.toLowerCase() === "reporter") return 1;
  return role.toLowerCase() === "volunteer" ? 2 : 3;
}

function usePhones(client: SimClient) {
  const [phones, setPhones] = useState<SimPhone[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    client.simPhones().then(setPhones).catch((e: unknown) => setError(String(e)));
  }, [client]);
  return { phones, error };
}

export function SimPage({ client = defaultClient, session }: { client?: SimClient; session?: StaffSession }) {
  const { phones, error } = usePhones(client);
  const [epoch, setEpoch] = useState(0);
  // Test phones (zz-*) stay out of the walkthrough grid; /sim?test=1 shows them for smoke tests.
  const [params] = useSearchParams();
  const shown = (phones ?? [])
    .filter((p) => params.get("test") === "1" || !p.id.startsWith("zz-"))
    .sort((a, b) => phoneRank(a) - phoneRank(b) || a.label.localeCompare(b.label));
  return (
    <>
      <header className="gm-simhead">
        <Brand />
        <span className="gm-spacer" />
        {!liveConfig && (
          <button type="button" className="gm-btn" onClick={() => { clearAll(); clearMedia(); setEpoch((e) => e + 1); }}>
            Clear chats
          </button>
        )}
        {liveConfig && session && (
          <>
            <span className="gm-meta">Signed in as {session.user}</span>
            <button type="button" className="gm-btn" onClick={session.signOut}>Sign out</button>
          </>
        )}
        <a href="/" target="_blank" rel="noopener">Open dashboard ↗</a>
      </header>
      <SimBanner />
      <main className="gm-page">
        {error && <p className="gm-error" role="alert">{error}</p>}
        {!phones && !error && <p className="gm-meta">Loading phones…</p>}
        <div className="gm-grid">
          {shown.map((p) => <PhoneSim key={`${p.id}-${epoch}`} client={client} phone={p} />)}
        </div>
      </main>
    </>
  );
}

export function SimPhonePage({ client = defaultClient }: { client?: SimClient }) {
  const { id } = useParams();
  const { phones, error } = usePhones(client);
  const phone = phones?.find((p) => p.id === id);
  return (
    <>
      <SimBanner />
      <main className="gm-page">
        <p><Link to="/sim">← All phones</Link></p>
        {error && <p className="gm-error" role="alert">{error}</p>}
        {phones && !phone && <p className="gm-error">Unknown phone “{id}”.</p>}
        {phone && <PhoneSim client={client} phone={phone} fullScreen />}
      </main>
    </>
  );
}
