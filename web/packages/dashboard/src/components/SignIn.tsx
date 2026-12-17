import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { currentStaffUser, staffSetNewPassword, staffSignIn, staffSignOut } from "@garmahat/shared/live";
import { liveConfig } from "../client";

/** Staff sign-in (Cognito) in live mode; transparent in mock mode. */
export interface StaffSession { user: string; signOut: () => void }

export function RequireStaff({ children }: { children: ReactNode | ((s: StaffSession) => ReactNode) }) {
  const [user, setUser] = useState<string | null | undefined>(liveConfig ? undefined : "mock");
  useEffect(() => {
    if (liveConfig) void currentStaffUser().then(setUser);
  }, []);
  if (!liveConfig || user) {
    return (
      <>
        {typeof children !== "function" && liveConfig && (
          <div className="gm-toolbar">
            <span className="gm-meta">Signed in as {user}</span>
            <button type="button" className="gm-btn" onClick={() => void staffSignOut().then(() => setUser(null))}>Sign out</button>
          </div>
        )}
        {typeof children === "function"
          ? children({ user: user ?? "mock", signOut: () => void staffSignOut().then(() => setUser(null)) })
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
