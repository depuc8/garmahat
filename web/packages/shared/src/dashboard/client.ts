import {
  CASE_QUERY, MAP_SNAPSHOT_QUERY, OPEN_CASES_QUERY, SHELTERS_QUERY, SYSTEM_STATUS_QUERY, VOLUNTEERS_QUERY,
} from "./operations";
import type { Alert, Case, CaseChange, CaseSummary, MapSnapshot, Mode, Shelter, SystemStatus, Volunteer } from "./types";

/** Subscription transport. AppSync websocket lands later; mocks install their own. */
export interface DashboardSubscribe {
  caseChanges(cityId: string, mode: Mode, cb: (c: CaseChange) => void): () => void;
  alerts(cityId: string, mode: Mode, cb: (a: Alert) => void): () => void;
}

export interface DashboardClientOptions {
  endpoint?: string;
  fetchImpl?: typeof fetch;
  subscribe?: DashboardSubscribe;
}

interface GqlResponse<T> { data?: T; errors?: { message: string }[] }

export class DashboardClient {
  private readonly endpoint: string;
  private readonly fetchImpl: typeof fetch;
  private readonly transport: DashboardSubscribe | undefined;

  constructor(opts: DashboardClientOptions = {}) {
    this.endpoint = opts.endpoint ?? "/graphql";
    this.fetchImpl = opts.fetchImpl ?? ((...a) => fetch(...a));
    this.transport = opts.subscribe;
  }

  private async request<T>(query: string, variables: Record<string, unknown>): Promise<T> {
    const res = await this.fetchImpl(this.endpoint, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ query, variables }),
    });
    if (!res.ok) throw new Error(`GraphQL HTTP ${res.status}`);
    const body = (await res.json()) as GqlResponse<T>;
    if (body.errors?.length || !body.data) throw new Error(body.errors?.[0]?.message ?? "GraphQL: no data");
    return body.data;
  }

  async openCases(cityId: string, mode: Mode): Promise<CaseSummary[]> {
    return (await this.request<{ openCases: CaseSummary[] }>(OPEN_CASES_QUERY, { cityId, mode })).openCases;
  }
  async mapSnapshot(cityId: string, mode: Mode): Promise<MapSnapshot> {
    return (await this.request<{ mapSnapshot: MapSnapshot }>(MAP_SNAPSHOT_QUERY, { cityId, mode })).mapSnapshot;
  }
  async caseById(id: string, timelineLimit = 100): Promise<Case | null> {
    return (await this.request<{ case: Case | null }>(CASE_QUERY, { id, timelineLimit })).case;
  }
  async volunteers(cityId: string, onDutyOnly = false): Promise<Volunteer[]> {
    return (await this.request<{ volunteers: Volunteer[] }>(VOLUNTEERS_QUERY, { cityId, onDutyOnly })).volunteers;
  }
  async shelters(cityId: string): Promise<Shelter[]> {
    return (await this.request<{ shelters: Shelter[] }>(SHELTERS_QUERY, { cityId })).shelters;
  }
  async systemStatus(cityId: string): Promise<SystemStatus> {
    return (await this.request<{ systemStatus: SystemStatus }>(SYSTEM_STATUS_QUERY, { cityId })).systemStatus;
  }
  onCaseChange(cityId: string, mode: Mode, cb: (c: CaseChange) => void): () => void {
    if (!this.transport) throw new Error("onCaseChange: no subscription transport configured");
    return this.transport.caseChanges(cityId, mode, cb);
  }
  onAlert(cityId: string, mode: Mode, cb: (a: Alert) => void): () => void {
    if (!this.transport) throw new Error("onAlert: no subscription transport configured");
    return this.transport.alerts(cityId, mode, cb);
  }
}
