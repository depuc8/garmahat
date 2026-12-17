export interface LiveConfig {
  graphqlUrl: string;
  userPoolId: string;
  userPoolClientId: string;
  region?: string;
}

/** Reads the three Vite env vars; undefined unless all are set (then the app stays on MSW mocks). */
export function liveConfigFromEnv(env: Record<string, string | undefined>): LiveConfig | undefined {
  const graphqlUrl = env.VITE_GRAPHQL_URL?.trim();
  const userPoolId = env.VITE_USER_POOL_ID?.trim();
  const userPoolClientId = env.VITE_USER_POOL_CLIENT_ID?.trim();
  return graphqlUrl && userPoolId && userPoolClientId ? { graphqlUrl, userPoolId, userPoolClientId } : undefined;
}
