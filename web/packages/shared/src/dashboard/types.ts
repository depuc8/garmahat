// Hand-written to match contracts/graphql/schema.graphql exactly (dashboard subset).
// AWSDateTime is an ISO-8601 string; AWSJSON arrives as a JSON string.

export type UrgencyLevel = "CRITICAL" | "HIGH" | "MEDIUM" | "LOW";
export type CaseState =
  | "NEW" | "NEEDS_INFO" | "DISPATCHING" | "ESCALATED" | "ASSIGNED" | "ON_SITE" | "RESOLVED" | "MERGED" | "CANCELLED";
export type OfferState = "PENDING" | "ACCEPTED" | "LOST_RACE" | "PASSED" | "EXPIRED" | "WITHDRAWN";
export type PassReason = "TOO_FAR" | "NO_STOCK" | "BUSY" | "OTHER";
export type Mode = "REAL" | "DRILL";
export type ShelterType = "MEN" | "WOMEN" | "FAMILY" | "MIXED" | "SPECIAL";
export type TravelMode = "WALKING" | "TWO_WHEELER" | "CAR";
export type VolunteerStatus = "FREE" | "BUSY" | "STALE" | "OFF_DUTY";
export type VolunteerChannel = "WHATSAPP" | "WEB" | "BOTH";
export type PositionSource = "WHATSAPP_PIN" | "MAP_PIN" | "GPS" | "TEST_PIN";
export type AlertKind =
  | "ESCALATION" | "MEDICAL" | "SOS" | "DELIVERY_FAILED" | "WATCHDOG_RELEASE" | "REVIEW_NEEDED"
  | "MERGE_REVIEW" | "DECLINED_MATCH" | "SYSTEM";
export type OutcomeCode =
  | "ITEMS_GIVEN" | "TAKEN_TO_SHELTER" | "DECLINED_HELP" | "NOT_FOUND" | "HANDED_TO_EMERGENCY" | "ALREADY_HELPED";
export type CancelReason = "REPORTER_CANCELLED" | "FALSE_REPORT" | "COORDINATOR_CLOSED";

export interface GeoPoint { lat: number; lng: number }
export interface Need { item: string; quantity: number }
export interface ItemQty { item: string; quantity: number }

export interface ScoreBreakdown {
  vulnerability: number; cold: number; exposure: number; waiting: number; score: number;
  level: UrgencyLevel; levelReason: string; redFlags: string[];
  apparentTemperatureC: number | null; weatherObservedAt: string | null;
}
export interface Person { ageGroup: string; sex: string; conditions: string[] }
export interface Triage {
  version: number; engine: string; modelId: string | null; promptVersion: string;
  summaryEn: string; summaryLocal: string; rationale: string | null; aiGeneratedFields: string[];
  peopleCount: number; peopleCountConfidence: string; people: Person[]; responsive: string;
  medicalRedFlags: string[]; needs: Need[]; confidence: number; createdAt: string; overriddenBy: string | null;
}
export interface CaseLocation {
  point: GeoPoint | null; address: string | null; landmark: string | null; zoneId: string | null; source: string | null;
}
export interface ReportSummary {
  id: string; channel: string; receivedAt: string; transcriptMasked: string | null;
  voiceUrl: string | null; blurredImageUrl: string | null;
}
export interface Offer {
  id: string; volunteerId: string; volunteerName: string; round: number; state: OfferState; rank: number;
  travelTimeS: number | null; timeSource: string | null; stockFit: number | null;
  sentAt: string; expiresAt: string; respondedAt: string | null; passReason: PassReason | null; rankingReasons: string;
}
export interface Assignment {
  volunteerId: string; volunteerName: string; claimedAt: string; etaS: number | null;
  reachedAt: string | null; releasedAt: string | null; releaseReason: string | null; recommendedShelterId: string | null;
}
export interface TimelineEvent {
  at: string; actor: string; action: string; fromState: CaseState | null; toState: CaseState | null;
  reason: string | null; details: string | null;
}
export interface TimelinePage { items: TimelineEvent[]; nextToken: string | null }

export interface CaseTrace {
  executionArn: string | null; executionConsoleUrl: string | null; logsInsightsUrl: string;
  triageRecord: string | null; transcriptUrl: string | null;
}

export interface Case {
  id: string; shortRef: string; cityId: string; mode: Mode; state: CaseState;
  urgencyScore: number; urgencyLevel: UrgencyLevel; medicalFlag: boolean;
  location: CaseLocation | null; peopleSummary: string | null; needs: Need[];
  triage: Triage | null; scoreBreakdown: ScoreBreakdown | null; reports: ReportSummary[]; offers: Offer[];
  assignment: Assignment | null; outcomes: OutcomeCode[]; cancelReason: CancelReason | null;
  mergedInto: string | null; parentCaseId: string | null; flags: string[];
  createdAt: string; unassignedSince: string | null; closedAt: string | null;
  timeline: TimelinePage;
  /** Null until the backend fills it in (B21). */
  trace?: CaseTrace | null;
}

export interface CaseSummary {
  id: string; shortRef: string; state: CaseState; urgencyLevel: UrgencyLevel; urgencyScore: number;
  medicalFlag: boolean; point: GeoPoint | null; peopleSummary: string | null; createdAt: string;
  escalated: boolean; assignedVolunteerName: string | null; flags: string[];
}

export interface Volunteer {
  id: string; name: string; zones: string[]; travelMode: TravelMode; languages: string[];
  vettingStatus: string; optIn: boolean; drillOptIn: boolean; active: boolean; onDuty: boolean;
  status: VolunteerStatus; channel: VolunteerChannel; position: GeoPoint | null;
  positionSource: PositionSource | null; positionAt: string | null; bag: ItemQty[];
  activeCaseId: string | null; assignmentsTonight: number;
}
export interface Shelter {
  id: string; name: string; type: ShelterType; point: GeoPoint; capacity: number;
  freeBeds: number | null; bedsUpdatedAt: string | null; fresh: boolean; openingHours: string | null; active: boolean;
  hasCaretaker: boolean;
}
export interface CollectionPoint {
  id: string; name: string; point: GeoPoint; hours: string | null; stock: ItemQty[]; reserved: ItemQty[];
}
export interface Hotspot { id: string; point: GeoPoint; radiusM: number; weight: number; source: string; lastSeen: string | null }
export interface SurgeStatus { active: boolean; since: string | null; trigger: string | null; forecastMinC: number | null }

export interface MapSnapshot {
  cases: CaseSummary[]; volunteers: Volunteer[]; shelters: Shelter[];
  collectionPoints: CollectionPoint[]; hotspots: Hotspot[]; surge: SurgeStatus | null;
}
export interface SystemStatus {
  timerScale: number; testingMode: boolean; whatsappChannel: string; modelId: string; weatherAgeMinutes: number | null;
}

/** Subscription payloads. `summary` is AWSJSON: a JSON string holding a CaseSummary. */
export interface CaseChange { cityId: string; mode: Mode; caseId: string; version: number; removed: boolean; summary: string }
export interface Alert { cityId: string; mode: Mode; id: string; kind: AlertKind; caseId: string | null; message: string; at: string; sound: boolean }

export interface VolunteerLink { volunteerId: string; url: string; expiresAt: string }
