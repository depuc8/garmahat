import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { currentStaffUser, staffSetNewPassword, staffSignIn, staffSignOut } from "@garmahat/shared/live";
import { liveConfig } from "../client";

/** Public judge account for WeMakeDevs Winter Hacks; every case and phone on this stage is fake demo data. */
export const JUDGE_LOGIN = { username: "judge", password: "WinterHacks-2026-Judge" };

export const SIGNED_OUT_EVENT = "gm-staff-signed-out";

/** Signs out and tells RequireStaff (anywhere on the page) to show the sign-in form again. */
export async function signOutStaff(): Promise<void> {
  await staffSignOut();
  window.dispatchEvent(new Event(SIGNED_OUT_EVENT));
}

/** Staff sign-in (Cognito) in live mode; transparent in mock mode. */
export interface StaffSession { user: string; signOut: () => void }

export function RequireStaff({ children }: { children: ReactNode | ((s: StaffSession) => ReactNode) }) {
  const [user, setUser] = useState<string | null | undefined>(liveConfig ? undefined : "mock");
  useEffect(() => {
    if (liveConfig) void currentStaffUser().then(setUser);
    const out = () => setUser(null);
    window.addEventListener(SIGNED_OUT_EVENT, out);
    return () => window.removeEventListener(SIGNED_OUT_EVENT, out);
  }, []);
  if (!liveConfig || user) {
    return (
      <>
        {typeof children !== "function" && liveConfig && (
          <div className="gm-toolbar">
            <span className="gm-meta">Signed in as {user}</span>
            <button type="button" className="gm-btn" onClick={() => void signOutStaff()}>Sign out</button>
          </div>
        )}
        {typeof children === "function"
          ? children({ user: user ?? "mock", signOut: () => void signOutStaff() })
          : children}
      </>
    );
  }
  if (user === undefined) return <p className="gm-meta">Checking sign-in…</p>;
  return <SignInForm onDone={() => void currentStaffUser().then(setUser)} />;
}

function SignInForm({ onDone }: { onDone: () => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [needsNew, setNeedsNew] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (needsNew) { await staffSetNewPassword(password); onDone(); }
      else if ((await staffSignIn(username, password)) === "signed-in") onDone();
      else { setNeedsNew(true); setPassword(""); }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="gm-page">
      <form className="gm-signin" onSubmit={(e) => void submit(e)} aria-labelledby="signin-title">
        <h1 id="signin-title">Staff sign-in</h1>
        <p className="gm-meta">Simulator access is limited to staff accounts.</p>
        {!needsNew && (
          <section className="gm-judge" aria-label="Judge account">
            <p><strong>Judges:</strong> sign in with username <code>{JUDGE_LOGIN.username}</code> and
              password <code>{JUDGE_LOGIN.password}</code>. All data here is fake demo data.</p>
            <button type="button" className="gm-btn"
              onClick={() => { setUsername(JUDGE_LOGIN.username); setPassword(JUDGE_LOGIN.password); }}>
              Use judge account
            </button>
          </section>
        )}
        {!needsNew && (
          <label>Username
            <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" required />
          </label>
        )}
        <label>{needsNew ? "New password" : "Password"}
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)}
            autoComplete={needsNew ? "new-password" : "current-password"} required />
        </label>
        {error && <p className="gm-error" role="alert">{error}</p>}
        <button type="submit" className="gm-btn" disabled={busy}>{needsNew ? "Set password" : "Sign in"}</button>
      </form>
    </main>
  );
}
