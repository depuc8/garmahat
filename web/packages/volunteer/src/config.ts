import { VolunteerClient, fetchTransport } from "./client";
import { createLiveAuth, createMockAuth } from "./auth";
import { onMockChange } from "./mocks/store";

const env = import.meta.env as Record<string, string | undefined>;
/** Live only when VITE_GRAPHQL_URL and VITE_VOL_USER_POOL_CLIENT_ID are set; VITE_VOLUNTEER_MOCK=1 keeps the mocks even then. */
export const mocked = !env.VITE_GRAPHQL_URL || !env.VITE_VOL_USER_POOL_CLIENT_ID || env.VITE_VOLUNTEER_MOCK === "1";
export const auth = mocked ? createMockAuth() : createLiveAuth({ clientId: env.VITE_VOL_USER_POOL_CLIENT_ID! });
export const client = new VolunteerClient(fetchTransport(mocked ? "/graphql" : env.VITE_GRAPHQL_URL!, () => auth.current()?.token ?? null));
/** Push stand-in: mocks fire on change. Live, the app polls `me` (onMyEvents arrives with the backend). */
export const subscribe: ((cb: () => void) => () => void) | undefined = mocked ? onMockChange : undefined;
