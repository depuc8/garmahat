import {
  ADD_CASE_NOTE_MUTATION, ASSIGN_CASE_MUTATION, ISSUE_VOLUNTEER_LINK_MUTATION, PROMPT_BEDS_MUTATION, SET_URGENCY_MUTATION,
  CASE_QUERY, MAP_SNAPSHOT_QUERY, OPEN_CASES_QUERY, SHELTERS_QUERY, SYSTEM_STATUS_QUERY, VOLUNTEERS_QUERY,
} from "./operations";
import type {
  Alert, Case, CaseChange, CaseSummary, MapSnapshot, Mode, Shelter, SystemStatus, VolunteerLink, TimelineEvent, UrgencyLevel, Volunteer,
} from "./types";

/** Subscription transport. AppSync websocket lands later; mocks install their own. */
export interface DashboardSubscribe {
  caseChanges(cityId: string, mode: Mode, cb: (c: CaseChange) => void): () => void;
  alerts(cityId: string, mode: Mode, cb: (a: Alert) => void): () => void;
  /** Optional: reports whether the push channel is up. The UI polls every 10 s while it is down. */
  onConnection?(cb: (connected: boolean) => void): () => void;
}

/** Transport for queries and mutations. Default: fetch POST to `endpoint` (MSW in mock mode). Live: Amplify. */
export type DashboardRequest = <T>(query: string, variables: Record<string, unknown>) => Promise<T>;

export interface DashboardClientOptions {
  endpoint?: string;
  request?: DashboardRequest;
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
    this.custom = opts.request;
  }

  private readonly custom: DashboardRequest | undefined;

  private async request<T>(query: string, variables: Record<string, unknown>): Promise<T> {
    if (this.custom) return this.custom<T>(query, variables);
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
  async assignCase(caseId: string, volunteerId: string, reason: string): Promise<Case | null> {
    return (await this.request<{ assignCase: Case | null }>(ASSIGN_CASE_MUTATION, { caseId, volunteerId, reason })).assignCase;
  }
  /** One-time sign-in link for a volunteer (single use, 15 min). Callers must never log the URL. */
  async issueVolunteerLink(volunteerId: string): Promise<VolunteerLink> {
    return (await this.request<{ issueVolunteerLink: VolunteerLink }>(ISSUE_VOLUNTEER_LINK_MUTATION, { volunteerId })).issueVolunteerLink;
  }
  async setUrgency(caseId: string, level: UrgencyLevel, reason: string): Promise<Case | null> {
    return (await this.request<{ setUrgency: Case | null }>(SET_URGENCY_MUTATION, { caseId, level, reason })).setUrgency;
  }
  async addCaseNote(caseId: string, note: string): Promise<TimelineEvent | null> {
    return (await this.request<{ addCaseNote: TimelineEvent | null }>(ADD_CASE_NOTE_MUTATION, { caseId, note })).addCaseNote;
  }
  /** Texts the shelter caretaker's (simulated) phone asking for the free-bed count. */
  async promptBeds(shelterId: string): Promise<boolean> {
    return (await this.request<{ promptBeds: boolean | null }>(PROMPT_BEDS_MUTATION, { shelterId })).promptBeds === true;
  }
  /** Subscribe to push-channel health. No-op when the transport does not report it. */
  onConnection(cb: (connected: boolean) => void): () => void {
    return this.transport?.onConnection?.(cb) ?? (() => {});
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
