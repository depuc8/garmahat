/** True for AppSync/GraphQL "Not Authorized" / "Unauthorized" errors (a session token without the coordinator group). */
export function isAuthError(e: unknown): boolean {
  const msg = e instanceof Error ? e.message : typeof e === "string" ? e : "";
  return /not authori[sz]ed|unauthori[sz]ed/i.test(msg);
}

export const AUTH_ERROR_TEXT = "Your session doesn't have coordinator access. Sign out and sign in again.";
