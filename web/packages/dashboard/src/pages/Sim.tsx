import { Brand } from "../components/Brand";
import { useEffect, useState, type CSSProperties } from "react";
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

// Demo scenes: each shows only the phones one part of the walkthrough needs.
const isMain = (p: SimPhone) => p.id === "riya" || p.id === "sim-riya";
const hasRole = (p: SimPhone, role: string) => p.role.toLowerCase() === role;
const ALL_SCENE = { id: "all", label: "All phones", show: null };
export const SCENES: { id: string; label: string; show: ((p: SimPhone) => boolean) | null }[] = [
  { id: "report", label: "Report", show: (p) => hasRole(p, "reporter") },
  { id: "volunteers", label: "Volunteers", show: (p) => isMain(p) || hasRole(p, "volunteer") },
  { id: "shelter", label: "Shelter", show: (p) => isMain(p) || hasRole(p, "shelter") },
  ALL_SCENE,
];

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
  const [params, setParams] = useSearchParams();
  const scene = SCENES.find((s) => s.id === params.get("scene")) ?? ALL_SCENE;
  const inScene = (p: SimPhone) => !scene.show || scene.show(p);
  const pick = (id: string) => setParams((prev) => { const n = new URLSearchParams(prev); n.set("scene", id); return n; });
  const shown = (phones ?? [])
    .filter((p) => params.get("test") === "1" || !p.id.startsWith("zz-"))
    .sort((a, b) => phoneRank(a) - phoneRank(b) || a.label.localeCompare(b.label));
  return (
    <>
      <header className="gm-simhead">
        <Brand />
        <SimBanner />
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
      <main className="gm-page">
        <nav className="gm-scenes" aria-label="Demo scene">
          {SCENES.map((s) => (
            <button key={s.id} type="button" className={`gm-btn${s.id === scene.id ? " gm-primary" : ""}`}
              aria-pressed={s.id === scene.id} onClick={() => pick(s.id)}>{s.label}</button>
          ))}
        </nav>
        {error && <p className="gm-error" role="alert">{error}</p>}
        {!phones && !error && <p className="gm-meta">Loading phones…</p>}
        <div className={scene.show ? "gm-grid gm-grid-scene" : "gm-grid"}
          style={scene.show ? ({ "--cols": shown.filter(inScene).length } as CSSProperties) : undefined}>
          {/* Phones outside the scene stay mounted (live threads), just hidden. */}
          {shown.map((p) => (
            <div key={`${p.id}-${epoch}`} className="gm-slot" hidden={!inScene(p)}>
              <PhoneSim client={client} phone={p} />
            </div>
          ))}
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
