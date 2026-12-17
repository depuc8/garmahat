import { SimClient } from "@garmahat/shared";
import { subscribe } from "./mocks/store";

// Mocked transport for v0; T09 swaps in AppSync.
export const simClient = new SimClient({ subscribe });
