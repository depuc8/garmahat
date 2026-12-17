import { DashboardClient, SimClient, liveConfigFromEnv } from "@garmahat/shared";
import { createAppSyncDashClient, createAppSyncSimClient, configureAmplify } from "@garmahat/shared/live";
import { subscribe } from "./mocks/store";
import { dashSubscribe } from "./mocks/dashStore";

/** Set when VITE_GRAPHQL_URL, VITE_USER_POOL_ID and VITE_USER_POOL_CLIENT_ID are all present. */
export const liveConfig = liveConfigFromEnv(import.meta.env as Record<string, string | undefined>);
if (liveConfig) configureAmplify(liveConfig);

// Live: simulator talks to AppSync (Cognito staff sign-in). Otherwise MSW mocks (CI, local dev).
export const simClient: SimClient = liveConfig ? createAppSyncSimClient() : new SimClient({ subscribe });
// Dashboard: live AppSync when configured (resolvers land with T18); VITE_DASH_MOCK=1 keeps the MSW mocks even then.
export const dashMocked = !liveConfig || import.meta.env.VITE_DASH_MOCK === "1";
export const dashClient: DashboardClient = dashMocked ? new DashboardClient({ subscribe: dashSubscribe }) : createAppSyncDashClient();
export const CITY = "patna";
export const MODE = "REAL" as const;
