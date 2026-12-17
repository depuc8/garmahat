/** Pluggable sign-in for one-time links. The real Cognito exchange lands with the backend (T18). */
export interface Session { token: string; volunteerId: string }
export interface VolunteerAuth {
  readonly mocked: boolean;
  /** Exchange the one-time token from the link for a session. Rejects when the link is invalid or used. */
  signIn(token: string): Promise<Session>;
  current(): Session | null;
  signOut(): void;
}

/** Mock: any non-empty token is accepted. Labelled in the UI as a demo build. */
export function createMockAuth(): VolunteerAuth {
  let session: Session | null = null;
  return {
    mocked: true,
    async signIn(token) {
      if (!token.trim()) throw new Error("empty token");
      session = { token, volunteerId: "01MOCKVOLUNTEER00000000A1" };
      return session;
    },
    current: () => session,
    signOut() { session = null; },
  };
}

/** Placeholder for the real exchange so wiring it later is a one-file change. */
export function createLiveAuth(): VolunteerAuth {
  return {
    mocked: false,
    signIn: () => Promise.reject(new Error("One-time link sign-in is not wired to Cognito yet")),
    current: () => null,
    signOut() {},
  };
}

/** Reads `?token=` or `#token=` and removes it from the address bar so it is not kept in history. */
export function takeTokenFromUrl(loc: Pick<Location, "search" | "hash" | "pathname">, replace?: (url: string) => void): string | null {
  const fromSearch = new URLSearchParams(loc.search);
  const fromHash = new URLSearchParams(loc.hash.replace(/^#/, ""));
  const token = fromSearch.get("token") ?? fromHash.get("token");
  if (token && replace) {
    fromSearch.delete("token");
    const rest = fromSearch.toString();
    replace(loc.pathname + (rest ? `?${rest}` : ""));
  }
  return token;
}
