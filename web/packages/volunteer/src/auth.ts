/** Pluggable sign-in for one-time links (mock for demos, Cognito CUSTOM_AUTH when live). */
export interface Session { token: string; volunteerId: string }
export interface VolunteerAuth {
  readonly mocked: boolean;
  /** Exchange the one-time token from the link for a session. Rejects when the link is invalid or used. */
  signIn(token: string, volunteerId?: string): Promise<Session>;
  /** Live only: resume from the stored refresh token after a reload. */
  restore?(): Promise<Session | null>;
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

const REGION = "ap-south-1";
const COGNITO_URL = `https://cognito-idp.${REGION}.amazonaws.com/`;
const REFRESH_KEY = "garmahat.vol.refresh";
const REFRESH_USER_KEY = "garmahat.vol.user";

export interface LiveAuthOptions {
  clientId: string;
  fetchImpl?: typeof fetch;
  storage?: Pick<Storage, "getItem" | "setItem" | "removeItem">;
  now?: () => number;
}

interface AuthResult { IdToken?: string; RefreshToken?: string; ExpiresIn?: number }

/** Decodes the expiry (ms) from a JWT payload; falls back to ExpiresIn or 55 min. Never logs the token. */
function expiryMs(idToken: string, now: number, expiresIn?: number): number {
  try {
    const payload = JSON.parse(atob((idToken.split(".")[1] ?? "").replace(/-/g, "+").replace(/_/g, "/"))) as { exp?: number };
    if (payload.exp) return payload.exp * 1000;
  } catch { /* fall through */ }
  return now + (expiresIn ?? 3300) * 1000;
}

/** Cognito CUSTOM_AUTH with the one-time link token, via plain fetch (no auth library). */
export function createLiveAuth(opts: LiveAuthOptions): VolunteerAuth {
  const doFetch = opts.fetchImpl ?? ((...a: Parameters<typeof fetch>) => fetch(...a));
  const store = opts.storage ?? (typeof localStorage !== "undefined" ? localStorage : undefined);
  const now = opts.now ?? Date.now;
  let session: Session | null = null;
  let timer: ReturnType<typeof setTimeout> | undefined;

  const call = async <T,>(target: string, body: Record<string, unknown>): Promise<T> => {
    const res = await doFetch(COGNITO_URL, {
      method: "POST",
      headers: { "content-type": "application/x-amz-json-1.1", "x-amz-target": `AWSCognitoIdentityProviderService.${target}` },
      body: JSON.stringify({ ClientId: opts.clientId, ...body }),
    });
    if (!res.ok) throw new Error(`cognito ${target} ${res.status}`);
    return (await res.json()) as T;
  };

  const schedule = (volunteerId: string, exp: number) => {
    if (timer) clearTimeout(timer);
    const wait = Math.max(5_000, exp - now() - 120_000);
    timer = setTimeout(() => { void refresh(volunteerId); }, Math.min(wait, 2_000_000_000));
  };
  const adopt = (volunteerId: string, r: AuthResult): Session => {
    if (!r.IdToken) throw new Error("no id token");
    if (r.RefreshToken) { store?.setItem(REFRESH_KEY, r.RefreshToken); store?.setItem(REFRESH_USER_KEY, volunteerId); }
    session = { token: r.IdToken, volunteerId };
    schedule(volunteerId, expiryMs(r.IdToken, now(), r.ExpiresIn));
    return session;
  };
  const drop = () => {
    session = null;
    if (timer) clearTimeout(timer);
    store?.removeItem(REFRESH_KEY); store?.removeItem(REFRESH_USER_KEY);
  };
  async function refresh(volunteerId: string): Promise<Session | null> {
    const refreshToken = store?.getItem(REFRESH_KEY);
    if (!refreshToken) return null;
    try {
      const out = await call<{ AuthenticationResult?: AuthResult }>("InitiateAuth", {
        AuthFlow: "REFRESH_TOKEN_AUTH", AuthParameters: { REFRESH_TOKEN: refreshToken },
      });
      return adopt(volunteerId, out.AuthenticationResult ?? {});
    } catch {
      drop();
      return null;
    }
  }

  return {
    mocked: false,
    async signIn(token, volunteerId) {
      if (!volunteerId || !token) throw new Error("This link is incomplete. Ask your coordinator for a new link.");
      try {
        const start = await call<{ Session?: string }>("InitiateAuth", { AuthFlow: "CUSTOM_AUTH", AuthParameters: { USERNAME: volunteerId } });
        const done = await call<{ AuthenticationResult?: AuthResult }>("RespondToAuthChallenge", {
          ChallengeName: "CUSTOM_CHALLENGE", Session: start.Session, ChallengeResponses: { USERNAME: volunteerId, ANSWER: token },
        });
        return adopt(volunteerId, done.AuthenticationResult ?? {});
      } catch {
        throw new Error("This link was already used or has expired. Ask your coordinator for a new link.");
      }
    },
    async restore() {
      const user = store?.getItem(REFRESH_USER_KEY);
      return user ? refresh(user) : null;
    },
    current: () => session,
    signOut: drop,
  };
}

/** Reads `#u=<volunteerId>&t=<token>` and removes it from the address bar (falls back to the old `?token=`). */
export function takeLinkFromUrl(loc: Pick<Location, "search" | "hash" | "pathname">, replace?: (url: string) => void): { volunteerId?: string; token: string } | null {
  const h = new URLSearchParams(loc.hash.replace(/^#/, ""));
  const t = h.get("t");
  if (!t) {
    const legacy = takeTokenFromUrl(loc, replace);
    return legacy ? { token: legacy } : null;
  }
  replace?.(loc.pathname + loc.search);
  return { volunteerId: h.get("u") ?? undefined, token: t };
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
