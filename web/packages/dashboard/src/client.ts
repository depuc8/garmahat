import { DashboardClient, SimClient } from "@garmahat/shared";
import { subscribe } from "./mocks/store";
import { dashSubscribe } from "./mocks/dashStore";

// Mocked transport for v0; T09 swaps in AppSync.
export const simClient = new SimClient({ subscribe });
export const dashClient = new DashboardClient({ subscribe: dashSubscribe });
export const CITY = "patna";
export const MODE = "REAL" as const;
