import { HttpResponse } from "msw";
import { graphql } from "msw/graphql";
import type { GeoPoint, ItemQty, PositionSource, TravelMode } from "../types";
import { markReached, mockSelf, recordOutcome, release, respond, setDuty, updatePosition } from "./store";

const gql = graphql.link("*/graphql");
// Plain Response return type: msw's GraphQL typings want a fixed body shape; payloads are checked by the schema test.
const ok = (data: object): Response => HttpResponse.json({ data });
const err = (message: string): Response => HttpResponse.json({ errors: [{ message }] });

export const handlers = [
  gql.query("Me", () => ok({ me: mockSelf() })),
  gql.mutation("SetDuty", ({ variables }) => {
    const v = variables as { onDuty: boolean; position?: GeoPoint; travelMode?: TravelMode };
    return ok({ setDuty: setDuty(v.onDuty, v.position, v.travelMode) });
  }),
  gql.mutation("UpdatePosition", ({ variables }) => {
    const v = variables as { position: GeoPoint; source: PositionSource };
    return ok({ updatePosition: updatePosition(v.position, v.source) });
  }),
  gql.mutation("RespondToOffer", ({ variables }) => {
    const v = variables as { offerId: string; accept: boolean; clientRequestId: string };
    return ok({ respondToOffer: respond(v.offerId, v.accept, v.clientRequestId) });
  }),
  gql.mutation("MarkReached", ({ variables }) => {
    const c = markReached((variables as { caseId: string }).caseId);
    return c ? ok({ markReached: c }) : err("Case is not assigned to you");
  }),
  gql.mutation("RecordOutcome", ({ variables }) => {
    const v = variables as { caseId: string; itemsGiven?: ItemQty[] };
    const c = recordOutcome(v.caseId, v.itemsGiven);
    return c ? ok({ recordOutcome: c }) : err("Case is not assigned to you");
  }),
  gql.mutation("ReleaseCase", ({ variables }) => ok({ releaseCase: release((variables as { caseId: string }).caseId) })),
];
