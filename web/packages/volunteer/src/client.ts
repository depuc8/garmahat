import {
  ME_QUERY, MARK_REACHED_MUTATION, RECORD_OUTCOME_MUTATION, RELEASE_CASE_MUTATION, RESPOND_TO_OFFER_MUTATION,
  SET_DUTY_MUTATION, UPDATE_POSITION_MUTATION,
} from "./operations";
import type {
  GeoPoint, ItemQty, OfferResponseResult, OutcomeCode, PassReason, PositionSource, TravelMode, VolunteerCaseView, VolunteerSelf,
} from "./types";

export type VolunteerRequest = <T>(query: string, variables: Record<string, unknown>) => Promise<T>;
interface GqlResponse<T> { data?: T; errors?: { message: string }[] }

/** fetch-based transport. AppSync accepts the Cognito token in the Authorization header. */
export function fetchTransport(endpoint: string, getToken: () => string | null): VolunteerRequest {
  return async <T,>(query: string, variables: Record<string, unknown>): Promise<T> => {
    const token = getToken();
    const res = await fetch(endpoint, {
      method: "POST",
      headers: { "content-type": "application/json", ...(token ? { authorization: token } : {}) },
      body: JSON.stringify({ query, variables }),
    });
    if (!res.ok) throw new Error(`GraphQL HTTP ${res.status}`);
    const body = (await res.json()) as GqlResponse<T>;
    if (body.errors?.length || !body.data) throw new Error(body.errors?.[0]?.message ?? "GraphQL: no data");
    return body.data;
  };
}

export class VolunteerClient {
  constructor(private readonly request: VolunteerRequest) {}

  async me(): Promise<VolunteerSelf> { return (await this.request<{ me: VolunteerSelf }>(ME_QUERY, {})).me; }
  async setDuty(onDuty: boolean, position?: GeoPoint, travelMode?: TravelMode): Promise<VolunteerSelf> {
    return (await this.request<{ setDuty: VolunteerSelf }>(SET_DUTY_MUTATION, { onDuty, position, travelMode })).setDuty;
  }
  async updatePosition(position: GeoPoint, source: PositionSource, accuracyM?: number): Promise<boolean> {
    return (await this.request<{ updatePosition: boolean }>(UPDATE_POSITION_MUTATION, { position, accuracyM, source })).updatePosition;
  }
  /** `clientRequestId` makes retries idempotent: reuse the same id when retrying one tap. */
  async respondToOffer(offerId: string, accept: boolean, clientRequestId: string, passReason?: PassReason): Promise<OfferResponseResult> {
    return (await this.request<{ respondToOffer: OfferResponseResult }>(RESPOND_TO_OFFER_MUTATION, {
      offerId, accept, passReason, clientRequestId,
    })).respondToOffer;
  }
  async markReached(caseId: string): Promise<VolunteerCaseView> {
    return (await this.request<{ markReached: VolunteerCaseView }>(MARK_REACHED_MUTATION, { caseId })).markReached;
  }
  async recordOutcome(caseId: string, codes: OutcomeCode[], extra: { itemsGiven?: ItemQty[]; shelterId?: string; note?: string } = {}): Promise<VolunteerCaseView> {
    return (await this.request<{ recordOutcome: VolunteerCaseView }>(RECORD_OUTCOME_MUTATION, { caseId, codes, ...extra })).recordOutcome;
  }
  async releaseCase(caseId: string, reason?: string): Promise<boolean> {
    return (await this.request<{ releaseCase: boolean }>(RELEASE_CASE_MUTATION, { caseId, reason })).releaseCase;
  }
}
