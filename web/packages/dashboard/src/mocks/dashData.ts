import type {
  Case, CaseState, CaseSummary, Offer, OfferState, Shelter, SystemStatus, TimelineEvent, UrgencyLevel, Volunteer,
} from "@garmahat/shared";

// Small Patna scenario. Everything here is fictional: first names only, no real numbers
// (transcripts carry no digits at all; phone numbers are masked server-side in the real system).

export const CITY_ID = "patna";
const T0 = Date.now();
const ago = (min: number): string => new Date(T0 - min * 60_000).toISOString();

export const SYSTEM_STATUS: SystemStatus = {
  timerScale: 1, testingMode: true, whatsappChannel: "SIMULATED", modelId: "stub-llm/1.0", weatherAgeMinutes: 12,
};

const vol = (id: string, name: string, lat: number, lng: number, status: Volunteer["status"], extra: Partial<Volunteer> = {}): Volunteer => ({
  id, name, zones: ["patna-central"], travelMode: "TWO_WHEELER", languages: ["hi", "en"], vettingStatus: "VETTED",
  optIn: true, drillOptIn: true, active: true, onDuty: status !== "OFF_DUTY", status, channel: "BOTH",
  position: { lat, lng }, positionSource: "TEST_PIN", positionAt: ago(2), bag: [{ item: "Blanket", quantity: 4 }],
  activeCaseId: null, assignmentsTonight: 0, ...extra,
});

export const VOLUNTEERS: Volunteer[] = [
  vol("vol-aman", "Aman", 25.6122, 85.1581, "BUSY", { activeCaseId: "case-2", assignmentsTonight: 2 }),
  vol("vol-neha", "Neha", 25.5967, 85.1214, "FREE"),
  vol("vol-kabir", "Kabir", 25.6043, 85.1342, "FREE", { travelMode: "WALKING", channel: "WHATSAPP" }),
  vol("vol-ishaan", "Ishaan", 25.5851, 85.1495, "BUSY", { activeCaseId: "case-5", travelMode: "CAR", assignmentsTonight: 1, channel: "WEB" }),
  vol("vol-meera", "Meera", 25.6205, 85.1103, "STALE", { positionAt: ago(40) }),
];

export const SHELTERS: Shelter[] = [
  {
    id: "shelter-gandhi", name: "Gandhi Maidan night shelter", type: "MIXED", point: { lat: 25.6125, lng: 85.1458 },
    capacity: 40, freeBeds: 12, bedsUpdatedAt: ago(8), fresh: true, openingHours: "18:00-08:00", active: true, hasCaretaker: false,
  },
  {
    id: "shelter-kankarbagh", name: "Danapur Women Night Shelter", type: "WOMEN", point: { lat: 25.5903, lng: 85.1702 },
    capacity: 24, freeBeds: 0, bedsUpdatedAt: ago(95), fresh: false, openingHours: "18:00-08:00", active: true, hasCaretaker: true,
  },
];

const ev = (min: number, actor: string, action: string, from: CaseState | null, to: CaseState | null, reason: string | null = null): TimelineEvent => ({
  at: ago(min), actor, action, fromState: from, toState: to, reason, details: null,
});

const offer = (n: number, vId: string, vName: string, state: OfferState, rank: number, sentMin: number, extra: Partial<Offer> = {}): Offer => ({
  id: `offer-${n}`, volunteerId: vId, volunteerName: vName, round: 1, state, rank, travelTimeS: 300 + rank * 120,
  timeSource: "ROUTE_ESTIMATE", stockFit: 1, sentAt: ago(sentMin), expiresAt: ago(sentMin - 3),
  respondedAt: state === "PENDING" || state === "EXPIRED" ? null : ago(sentMin - 1), passReason: null,
  rankingReasons: JSON.stringify({ distance: "near", stock: "blankets" }), ...extra,
});

interface Seed {
  n: number; state: CaseState; level: UrgencyLevel; score: number; min: number; lat: number; lng: number;
  people: string; needs: Case["needs"]; landmark: string; transcript: string; medical?: boolean; offers?: Offer[];
  assigned?: string; flags?: string[]; timeline: TimelineEvent[];
}

function buildCase(s: Seed): Case {
  const assignedVol = s.assigned ? VOLUNTEERS.find((v) => v.id === s.assigned) : undefined;
  return {
    id: `case-${s.n}`, shortRef: `GM-${100 + s.n}`, cityId: CITY_ID, mode: "REAL", state: s.state,
    urgencyScore: s.score, urgencyLevel: s.level, medicalFlag: s.medical ?? false,
    location: { point: { lat: s.lat, lng: s.lng }, address: null, landmark: s.landmark, zoneId: "patna-central", source: "TEST_PIN" },
    peopleSummary: s.people, needs: s.needs,
    triage: {
      version: 1, engine: "stub", modelId: "stub-llm/1.0", promptVersion: "stub-0", summaryEn: s.people,
      summaryLocal: s.people, rationale: "AI: stub (fixed rules, no model call)", aiGeneratedFields: ["summaryEn"],
      peopleCount: 2, peopleCountConfidence: "LOW", people: [], responsive: "YES", medicalRedFlags: s.medical ? ["not responsive"] : [],
      needs: s.needs, confidence: 0.5, createdAt: ago(s.min - 1), overriddenBy: null,
    },
    scoreBreakdown: {
      vulnerability: 2, cold: 3, exposure: 2, waiting: 1, score: s.score, level: s.level,
      levelReason: `${s.level} by stub scoring`, redFlags: s.medical ? ["not responsive"] : [],
      apparentTemperatureC: 7.5, weatherObservedAt: ago(12),
    },
    reports: [{
      id: `report-${s.n}`, channel: "SIMULATED_WHATSAPP", receivedAt: ago(s.min), transcriptMasked: s.transcript,
      voiceUrl: null, blurredImageUrl: null,
    }],
    offers: s.offers ?? [],
    assignment: assignedVol ? {
      volunteerId: assignedVol.id, volunteerName: assignedVol.name, claimedAt: ago(s.min - 6), etaS: 420,
      reachedAt: s.state === "ON_SITE" ? ago(2) : null, releasedAt: null, releaseReason: null, recommendedShelterId: "shelter-gandhi",
    } : null,
    outcomes: [], cancelReason: null, mergedInto: null, parentCaseId: null, flags: s.flags ?? [],
    createdAt: ago(s.min), unassignedSince: s.assigned ? null : ago(s.min - 2), closedAt: null,
    timeline: { items: s.timeline, nextToken: null },
    trace: {
      executionArn: `arn:aws:states:ap-south-1:000000000000:execution:mock:case-${s.n}`,
      executionConsoleUrl: `https://ap-south-1.console.aws.amazon.com/states/home?region=ap-south-1#/v2/executions/details/mock-case-${s.n}`,
      logsInsightsUrl: `https://ap-south-1.console.aws.amazon.com/cloudwatch/home?region=ap-south-1#logsV2:logs-insights?case_id=case-${s.n}`,
      triageRecord: JSON.stringify({ engine: "stub", modelId: "stub-llm/1.0", latencyMs: 40 + s.n }),
      transcriptUrl: `https://example.invalid/mock/transcripts/case-${s.n}`,
    },
  };
}

export const SEED_CASES: Case[] = [
  buildCase({
    n: 1, state: "ESCALATED", level: "CRITICAL", score: 92, min: 34, lat: 25.6118, lng: 85.1407, medical: true, flags: ["NOBODY_ACCEPTED"],
    people: "Elderly person lying near the station footbridge, not responding", needs: [{ item: "Blanket", quantity: 2 }, { item: "Medical help", quantity: 1 }],
    landmark: "Footbridge, Patna Junction", transcript: "There is an old man lying under the bridge, he is not moving, please send someone. My number is [number hidden]",
    offers: [
      offer(1, "vol-neha", "Neha", "EXPIRED", 1, 30), offer(2, "vol-ishaan", "Ishaan", "PASSED", 2, 30, { passReason: "TOO_FAR" }),
      offer(3, "vol-meera", "Meera", "EXPIRED", 3, 30),
    ],
    timeline: [
      ev(34, "reporter", "Report received", null, "NEW"), ev(33, "triage", "Triaged (AI: stub)", "NEW", "DISPATCHING"),
      ev(30, "dispatcher", "Round 1 offers sent", null, null), ev(22, "dispatcher", "Round 1 expired, nobody accepted", "DISPATCHING", "ESCALATED", "no acceptance within window"),
    ],
  }),
  buildCase({
    n: 2, state: "ASSIGNED", level: "HIGH", score: 74, min: 21, lat: 25.6081, lng: 85.1569,
    people: "Family of three sleeping outside the market, one child", needs: [{ item: "Blanket", quantity: 3 }, { item: "Shelter bed", quantity: 3 }],
    landmark: "Hardinge Park market gate", transcript: "A woman with two small children is sitting outside the market, they have no blankets.",
    assigned: "vol-aman",
    offers: [
      offer(4, "vol-aman", "Aman", "ACCEPTED", 1, 20), offer(5, "vol-kabir", "Kabir", "LOST_RACE", 2, 20),
      offer(6, "vol-ishaan", "Ishaan", "PASSED", 3, 20, { passReason: "BUSY" }),
    ],
    timeline: [
      ev(21, "reporter", "Report received", null, "NEW"), ev(20, "triage", "Triaged (AI: stub)", "NEW", "DISPATCHING"),
      ev(15, "Aman", "Accepted offer", "DISPATCHING", "ASSIGNED"),
    ],
  }),
  buildCase({
    n: 3, state: "DISPATCHING", level: "MEDIUM", score: 51, min: 9, lat: 25.5944, lng: 85.1262,
    people: "One man near the bus stand, awake, asking for a blanket", needs: [{ item: "Blanket", quantity: 1 }],
    landmark: "Bus stand, Patna", transcript: "Man at bus stand shivering, wants a blanket.",
    offers: [
      offer(7, "vol-neha", "Neha", "PENDING", 1, 2), offer(8, "vol-ishaan", "Ishaan", "PENDING", 2, 2),
      offer(9, "vol-kabir", "Kabir", "WITHDRAWN", 3, 2),
    ],
    timeline: [ev(9, "reporter", "Report received", null, "NEW"), ev(8, "triage", "Triaged (AI: stub)", "NEW", "DISPATCHING"), ev(2, "dispatcher", "Round 1 offers sent", null, null)],
  }),
  buildCase({
    n: 4, state: "NEEDS_INFO", level: "LOW", score: 22, min: 15, lat: 25.5862, lng: 85.1633,
    people: "Unclear: someone may be sleeping near the ghat", needs: [], landmark: "Near the ghat steps",
    transcript: "Someone is sleeping by the river maybe.",
    timeline: [ev(15, "reporter", "Report received", null, "NEW"), ev(14, "triage", "Asked reporter for location", "NEW", "NEEDS_INFO")],
  }),
  buildCase({
    n: 5, state: "ON_SITE", level: "HIGH", score: 68, min: 48, lat: 25.6039, lng: 85.1339,
    people: "Two people under a flyover, one coughing", needs: [{ item: "Blanket", quantity: 2 }, { item: "Hot drink", quantity: 2 }],
    landmark: "Flyover, Kargil Chowk", transcript: "Two people under the flyover and one is coughing a lot.", assigned: "vol-ishaan",
    offers: [offer(10, "vol-ishaan", "Ishaan", "ACCEPTED", 1, 45)],
    timeline: [
      ev(48, "reporter", "Report received", null, "NEW"), ev(45, "dispatcher", "Round 1 offers sent", "NEW", "DISPATCHING"),
      ev(40, "Ishaan", "Accepted offer", "DISPATCHING", "ASSIGNED"), ev(2, "Ishaan", "Reached the spot", "ASSIGNED", "ON_SITE"),
    ],
  }),
  buildCase({
    n: 6, state: "NEW", level: "MEDIUM", score: 47, min: 1, lat: 25.5998, lng: 85.1511,
    people: "One person near the temple steps", needs: [{ item: "Blanket", quantity: 1 }], landmark: "Temple steps",
    transcript: "A man is sleeping on the temple steps without a cover.",
    timeline: [ev(1, "reporter", "Report received", null, "NEW")],
  }),
];

export function summarize(c: Case): CaseSummary {
  return {
    id: c.id, shortRef: c.shortRef, state: c.state, urgencyLevel: c.urgencyLevel, urgencyScore: c.urgencyScore,
    medicalFlag: c.medicalFlag, point: c.location?.point ?? null, peopleSummary: c.peopleSummary, createdAt: c.createdAt,
    escalated: c.state === "ESCALATED", assignedVolunteerName: c.assignment?.volunteerName ?? null, flags: c.flags,
  };
}
