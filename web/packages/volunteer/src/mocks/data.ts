import type { OfferResponseResult, Shelter, Volunteer, VolunteerCaseView, VolunteerOfferView } from "../types";

// All fake: demo names and points around Patna, no real people.
export const MOCK_VOLUNTEER: Volunteer = {
  id: "01MOCKVOLUNTEER00000000A1", name: "Demo volunteer A", travelMode: "TWO_WHEELER", onDuty: false, status: "OFF_DUTY",
  position: null, positionSource: null, positionAt: null, activeCaseId: null,
  bag: [{ item: "blanket", quantity: 4 }, { item: "warm_clothes", quantity: 2 }, { item: "hot_drink", quantity: 0 }],
};

export const MOCK_SHELTER: Shelter = { id: "01MOCKSHELTER000000000001", name: "Demo night shelter, Kankarbagh", point: { lat: 25.5936, lng: 85.1645 }, freeBeds: 6 };

interface Spot { landmark: string; point: { lat: number; lng: number }; summary: string; needs: { item: string; quantity: number }[]; distanceM: number; etaS: number; level: VolunteerOfferView["level"] }
const SPOTS: Spot[] = [
  { landmark: "Near Gandhi Maidan, west gate", point: { lat: 25.6176, lng: 85.1411 }, summary: "One adult, sitting on the pavement, shivering, no blanket.", needs: [{ item: "blanket", quantity: 1 }], distanceM: 650, etaS: 300, level: "HIGH" },
  { landmark: "Boring Road crossing", point: { lat: 25.6093, lng: 85.1235 }, summary: "Two people under a bridge, asking for warm clothes.", needs: [{ item: "warm_clothes", quantity: 2 }, { item: "blanket", quantity: 2 }], distanceM: 2300, etaS: 780, level: "MEDIUM" },
  { landmark: "Behind Patna Junction, platform 10 side", point: { lat: 25.6003, lng: 85.1363 }, summary: "Elderly person lying down, hard to wake. Medical help may be needed.", needs: [{ item: "blanket", quantity: 1 }], distanceM: 480, etaS: 240, level: "CRITICAL" },
];

/** Scripted answers to an accept, so every state can be seen in the demo: accepted, lost race, withdrawn. */
export const RESPONSE_SCRIPT: OfferResponseResult[] = [
  { outcome: "ACCEPTED", message: "Assigned to you." },
  { outcome: "LOST_RACE", message: "Someone else accepted first." },
  { outcome: "WITHDRAWN", message: "The request was withdrawn." },
];

export function makeOffer(n: number, now: number, ttlMs = 90_000): VolunteerOfferView {
  const s = SPOTS[n % SPOTS.length]!;
  return {
    offerId: `01MOCKOFFER${String(n).padStart(15, "0")}`, caseRef: `GM-${4821 + n}`, level: s.level, summary: s.summary,
    distanceM: s.distanceM, etaS: s.etaS, landmark: s.landmark, needs: s.needs, expiresAt: new Date(now + ttlMs).toISOString(), drill: false,
  };
}

export function caseFromOffer(o: VolunteerOfferView, n: number, state: VolunteerCaseView["state"]): VolunteerCaseView {
  const s = SPOTS[n % SPOTS.length]!;
  return {
    caseId: `01MOCKCASE${String(n).padStart(16, "0")}`, caseRef: o.caseRef, state, point: s.point, landmark: s.landmark, summary: s.summary,
    needs: s.needs, directionsUrl: `https://www.openstreetmap.org/directions?to=${s.point.lat}%2C${s.point.lng}`, recommendedShelter: MOCK_SHELTER,
  };
}
