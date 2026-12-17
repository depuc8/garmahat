import { Amplify } from "aws-amplify";
import { generateClient } from "aws-amplify/api";
import { SimClient, type GqlRequest } from "../client";
import { DashboardClient, ON_ALERT_SUBSCRIPTION, ON_CASE_CHANGE_SUBSCRIPTION } from "../dashboard";
import type { Alert, CaseChange, DashboardRequest, DashboardSubscribe } from "../dashboard";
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

/** DashboardClient wired to AppSync: queries over Amplify, onCaseChange/onAlert over websockets with reconnect. */
export function createAppSyncDashClient(): DashboardClient {
  const api = generateClient() as unknown as GraphqlFn;
  const request: DashboardRequest = async <T>(query: string, variables: Record<string, unknown>) => {
    try {
      const res = (await api.graphql({ query, variables, authMode: "userPool" })) as { data?: T };
      if (!res.data) throw new Error("GraphQL: no data");
      return res.data;
    } catch (e) {
      throw new Error(errorMessage(e), { cause: e });
    }
  };
  const listeners = new Set<(up: boolean) => void>();
  let open = 0;
  const report = (up: boolean) => listeners.forEach((l) => l(up));
  const channel = <T, K extends string>(query: string, field: K) =>
    (cityId: string, mode: string, cb: (v: T) => void): (() => void) => {
      let up = false;
      const stop = resilientSubscribe<T>(
        (onNext, onError) => {
          const obs = api.graphql({ query, variables: { cityId, mode }, authMode: "userPool" }) as Observable<{ data?: Record<K, T | null> }>;
          const sub = obs.subscribe({
            next: ({ data }) => {
              const v = data?.[field];
              if (v) onNext(v);
            },
            error: (e) => { if (up) { up = false; open -= 1; } report(false); onError(e); },
          });
          // Optimistic: the socket opens lazily and AppSync sends nothing while quiet; an error flips this to "down".
          if (!up) { up = true; open += 1; if (open >= 1) report(true); }
          return { close: () => sub.unsubscribe() };
        },
        cb,
      );
      return () => { stop(); if (up) { up = false; open -= 1; } };
    };
  const transport: DashboardSubscribe = {
    caseChanges: (c, m, cb) => channel<CaseChange, "onCaseChange">(ON_CASE_CHANGE_SUBSCRIPTION, "onCaseChange")(c, m, cb),
    alerts: (c, m, cb) => channel<Alert, "onAlert">(ON_ALERT_SUBSCRIPTION, "onAlert")(c, m, cb),
    onConnection: (cb) => { listeners.add(cb); return () => void listeners.delete(cb); },
  };
  return new DashboardClient({ request, subscribe: transport });
}
