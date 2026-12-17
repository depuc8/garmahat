// Volunteer operations. Field selections follow contracts/graphql/schema.graphql;
// operations.test.ts validates every document against that schema.
const VOLUNTEER = `id name travelMode onDuty status position { lat lng } positionSource positionAt bag { item quantity } activeCaseId`;
const CASE_VIEW = `caseId caseRef state point { lat lng } landmark summary needs { item quantity } directionsUrl
  recommendedShelter { id name point { lat lng } freeBeds }`;
const SELF = `volunteer { ${VOLUNTEER} }
  activeCase { ${CASE_VIEW} }
  pendingOffers { offerId caseRef level summary distanceM etaS landmark needs { item quantity } expiresAt drill }`;

export const ME_QUERY = /* GraphQL */ `query Me { me { ${SELF} } }`;
export const SET_DUTY_MUTATION = /* GraphQL */ `
  mutation SetDuty($onDuty: Boolean!, $position: GeoPointInput, $travelMode: TravelMode) {
    setDuty(onDuty: $onDuty, position: $position, travelMode: $travelMode) { ${SELF} }
  }`;
export const UPDATE_POSITION_MUTATION = /* GraphQL */ `
  mutation UpdatePosition($position: GeoPointInput!, $accuracyM: Float, $source: PositionSource!) {
    updatePosition(position: $position, accuracyM: $accuracyM, source: $source)
  }`;
export const RESPOND_TO_OFFER_MUTATION = /* GraphQL */ `
  mutation RespondToOffer($offerId: ID!, $accept: Boolean!, $passReason: PassReason, $clientRequestId: ID!) {
    respondToOffer(offerId: $offerId, accept: $accept, passReason: $passReason, clientRequestId: $clientRequestId) { outcome message }
  }`;
export const MARK_REACHED_MUTATION = /* GraphQL */ `
  mutation MarkReached($caseId: ID!) { markReached(caseId: $caseId) { ${CASE_VIEW} } }`;
export const RECORD_OUTCOME_MUTATION = /* GraphQL */ `
  mutation RecordOutcome($caseId: ID!, $codes: [OutcomeCode!]!, $itemsGiven: [ItemQtyInput!], $shelterId: ID, $note: String) {
    recordOutcome(caseId: $caseId, codes: $codes, itemsGiven: $itemsGiven, shelterId: $shelterId, note: $note) { ${CASE_VIEW} }
  }`;
export const RELEASE_CASE_MUTATION = /* GraphQL */ `
  mutation ReleaseCase($caseId: ID!, $reason: String) { releaseCase(caseId: $caseId, reason: $reason) }`;
export const ON_MY_EVENTS_SUBSCRIPTION = /* GraphQL */ `
  subscription OnMyEvents($volunteerId: ID!) { onMyEvents(volunteerId: $volunteerId) { volunteerId kind at } }`;
