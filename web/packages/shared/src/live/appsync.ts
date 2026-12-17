import { Amplify } from "aws-amplify";
import { generateClient } from "aws-amplify/api";
import { SimClient, type GqlRequest } from "../client";
import { resilientSubscribe } from "../resilient";
import { ON_SIM_MESSAGE_SUBSCRIPTION } from "../client";
import type { LiveConfig } from "../liveConfig";
import type { SimMessage } from "../types";

export function configureAmplify(cfg: LiveConfig): void {
  Amplify.configure({
    Auth: { Cognito: { userPoolId: cfg.userPoolId, userPoolClientId: cfg.userPoolClientId } },
    API: { GraphQL: { endpoint: cfg.graphqlUrl, region: cfg.region ?? "ap-south-1", defaultAuthMode: "userPool" } },
  });
}

interface Observable<T> { subscribe(o: { next: (v: T) => void; error: (e: unknown) => void }): { unsubscribe(): void } }
interface GraphqlFn { graphql(opts: Record<string, unknown>, headers?: Record<string, string>): unknown }

function errorMessage(e: unknown): string {
  const errs = (e as { errors?: { message: string }[] } | undefined)?.errors;
  return errs?.[0]?.message ?? (e instanceof Error ? e.message : "GraphQL request failed");
}

/** SimClient wired to AppSync (Cognito user pool auth) through Amplify. Call configureAmplify first. */
export function createAppSyncSimClient(): SimClient {
  const api = generateClient() as unknown as GraphqlFn;
  const request: GqlRequest = async <T>(query: string, variables: Record<string, unknown>, headers?: Record<string, string>) => {
    try {
      const res = (await api.graphql({ query, variables, authMode: "userPool" }, headers)) as { data?: T };
      if (!res.data) throw new Error("GraphQL: no data");
      return res.data;
    } catch (e) {
      throw new Error(errorMessage(e), { cause: e });
    }
  };
  const client = new SimClient({ request });
  client.setSubscribe((phoneId, cb, opts) =>
    resilientSubscribe<SimMessage>(
      (onNext, onError) => {
        const obs = api.graphql({ query: ON_SIM_MESSAGE_SUBSCRIPTION, variables: { phoneId }, authMode: "userPool" }) as Observable<{
          data?: { onSimMessage?: SimMessage | null };
        }>;
        const sub = obs.subscribe({
          next: ({ data }) => { if (data?.onSimMessage) onNext(data.onSimMessage); },
          error: onError,
        });
        return { close: () => sub.unsubscribe() };
      },
      cb,
      { onReconnect: opts?.onReconnect },
    ),
  );
  return client;
}
