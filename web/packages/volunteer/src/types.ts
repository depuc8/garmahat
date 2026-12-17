// Types mirror contracts/graphql/schema.graphql (volunteer operations only).
export type UrgencyLevel = "CRITICAL" | "HIGH" | "MEDIUM" | "LOW";
export type CaseState = "NEW" | "NEEDS_INFO" | "DISPATCHING" | "ESCALATED" | "ASSIGNED" | "ON_SITE" | "RESOLVED" | "MERGED" | "CANCELLED";
export type OutcomeCode = "ITEMS_GIVEN" | "TAKEN_TO_SHELTER" | "DECLINED_HELP" | "NOT_FOUND" | "HANDED_TO_EMERGENCY" | "ALREADY_HELPED";
export type PassReason = "TOO_FAR" | "NO_STOCK" | "BUSY" | "OTHER";
export type PositionSource = "WHATSAPP_PIN" | "MAP_PIN" | "GPS" | "TEST_PIN";
export type TravelMode = "WALKING" | "TWO_WHEELER" | "CAR";
export type VolunteerStatus = "FREE" | "BUSY" | "STALE" | "OFF_DUTY";

export interface GeoPoint { lat: number; lng: number }
export interface ItemQty { item: string; quantity: number }

export interface Volunteer {
  id: string;
  name: string;
  travelMode: TravelMode;
  onDuty: boolean;
  status: VolunteerStatus;
  position: GeoPoint | null;
  positionSource: PositionSource | null;
  positionAt: string | null;
  bag: ItemQty[];
  activeCaseId: string | null;
}
export interface Shelter { id: string; name: string; point: GeoPoint; freeBeds: number | null }
export interface VolunteerOfferView {
  offerId: string; caseRef: string; level: UrgencyLevel; summary: string; distanceM: number | null; etaS: number | null;
  landmark: string | null; needs: ItemQty[]; expiresAt: string; drill: boolean;
}
export interface VolunteerCaseView {
  caseId: string; caseRef: string; state: CaseState; point: GeoPoint; landmark: string | null; summary: string;
  needs: ItemQty[]; directionsUrl: string; recommendedShelter: Shelter | null;
}
export interface VolunteerSelf { volunteer: Volunteer; activeCase: VolunteerCaseView | null; pendingOffers: VolunteerOfferView[] }
export interface OfferResponseResult { outcome: string; message: string }
