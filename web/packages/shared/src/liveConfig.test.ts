import { expect, it } from "vitest";
import { liveConfigFromEnv } from "./liveConfig";

it("is live only when all three env vars are set", () => {
  expect(liveConfigFromEnv({})).toBeUndefined();
  expect(liveConfigFromEnv({ VITE_GRAPHQL_URL: "https://x/graphql", VITE_USER_POOL_ID: "p" })).toBeUndefined();
  expect(liveConfigFromEnv({ VITE_GRAPHQL_URL: "https://x/graphql", VITE_USER_POOL_ID: "p", VITE_USER_POOL_CLIENT_ID: "c" }))
    .toEqual({ graphqlUrl: "https://x/graphql", userPoolId: "p", userPoolClientId: "c" });
});
