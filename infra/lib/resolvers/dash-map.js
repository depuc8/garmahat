// Pure mapping from core-table items to the GraphQL types the dashboard reads.
//
// This file is concatenated into every APPSYNC_JS dashboard resolver (the `export`
// keywords are stripped there) and unit-tested directly with vitest. Keep to the
// APPSYNC_JS subset: no classic for loops, while, try/catch, regular expressions,
// Date, Set, Map or classes. Functions receive `env = { nowMs, parse }` so that they
// stay pure; resolvers pass util.time helpers, tests pass Date.
//
// Items come from adapters/dynamo.py and tools/seed/patna.py. Triage records keep the
// contract's snake_case keys; everything else is camelCase.

const LEVELS = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'];
const STALE_POSITION_MS = 20 * 60 * 1000; // PLAN stale position: 20 min
const FRESH_BEDS_MS = 4 * 60 * 60 * 1000; // PLAN bed freshness: 4 h

const upper = (value, fallback) => (typeof value === 'string' ? value.toUpperCase() : fallback);
const geo = (p) => (p && typeof p.lat === 'number' && typeof p.lng === 'number' ? { lat: p.lat, lng: p.lng } : null);
const qty = (map) => Object.keys(map ?? {}).map((item) => ({ item, quantity: map[item] }));
const ageMs = (env, at) => (typeof at === 'string' ? env.nowMs - env.parse(at) : null);
// AWSJSON must be returned as an object; a string would be encoded twice.
const asObject = (value) => (typeof value === 'string' ? JSON.parse(value) : value);

export function caseSummary(item) {
  return {
    id: item.caseId ?? item.PK.slice(5),
    shortRef: item.shortRef,
    state: item.state,
    urgencyLevel: item.urgencyLevel ?? LEVELS[(item.queueRank ?? 2) - 1] ?? 'MEDIUM',
    urgencyScore: item.urgencyScore ?? 0,
    medicalFlag: item.medicalFlag ?? false,
    point: geo(item.location && item.location.point),
    peopleSummary: item.peopleSummary ?? item.summaryEn ?? null,
    createdAt: item.createdAt,
    escalated: item.state === 'ESCALATED',
    assignedVolunteerName: item.assignedVolunteerName ?? null,
    flags: item.flags ?? [],
  };
}

export function openCases(items, mode) {
  if (mode === 'DRILL') return [];
  return items.filter((item) => (item.mode ?? 'real') === 'real').map(caseSummary);
}

export function volunteerOf(item, env) {
  const age = ageMs(env, item.lastPosAt);
  let status = 'FREE';
  if (!item.active || !item.onDuty) status = 'OFF_DUTY';
  else if (item.activeCaseId || (item.activeCount ?? 0) > 0) status = 'BUSY';
  else if (age === null || age > STALE_POSITION_MS) status = 'STALE';
  const channel = item.channel === 'web' ? 'WEB' : item.channel === 'both' ? 'BOTH' : 'WHATSAPP';
  return {
    id: item.volunteerId ?? item.id ?? item.PK.slice(4),
    name: item.name,
    zones: item.zones ?? [],
    travelMode: upper(item.travelMode, 'WALKING'),
    languages: item.languages ?? [],
    vettingStatus: item.vettingStatus ?? 'unknown',
    optIn: item.optIn ?? false,
    drillOptIn: item.drillOptIn ?? false,
    active: item.active ?? false,
    onDuty: item.onDuty ?? false,
    status,
    channel,
    position: geo(item.lastPos),
    positionSource: upper(item.positionSource, null),
    positionAt: item.lastPosAt ?? null,
    bag: qty(item.bag),
    activeCaseId: item.activeCaseId ?? null,
    assignmentsTonight: item.assignmentsTonight ?? 0,
  };
}

export function volunteerList(items, env) {
  return items.map((item) => volunteerOf(item, env));
}

export function shelterOf(item, env) {
  const age = ageMs(env, item.bedsUpdatedAt);
  return {
    id: item.id ?? item.PK.slice(8),
    name: item.name,
    type: upper(item.type, 'MIXED'),
    point: geo(item.location),
    capacity: item.capacity ?? 0,
    freeBeds: item.freeBeds ?? null,
    bedsUpdatedAt: item.bedsUpdatedAt ?? null,
    fresh: age !== null && age <= FRESH_BEDS_MS,
    openingHours: item.openingHours ?? null,
    active: item.active ?? false,
    hasCaretaker: item.caretakerParty ? true : false,
  };
}

export function shelterList(items, env) {
  return items.filter((item) => geo(item.location)).map((item) => shelterOf(item, env));
}

export function collectionPointList(items) {
  return items.filter((item) => geo(item.location)).map((item) => ({
    id: item.id ?? item.PK.slice(3),
    name: item.name,
    point: geo(item.location),
    hours: item.hours ?? null,
    stock: qty(item.stock),
    reserved: qty(item.reserved),
  }));
}

export function hotspotList(items) {
  return items.filter((item) => geo(item.centroid)).map((item) => ({
    id: item.id ?? item.SK.slice(8),
    point: geo(item.centroid),
    radiusM: item.radius ?? 0,
    weight: item.weight ?? 1,
    source: item.source ?? 'manual',
    lastSeen: item.lastSeen ?? null,
  }));
}

export function mapSnapshot(stash, mode, env) {
  return {
    cases: openCases(stash.open, mode),
    volunteers: volunteerList(stash.onDuty, env),
    shelters: shelterList(stash.shelters, env),
    collectionPoints: collectionPointList(stash.collectionPoints),
    hotspots: hotspotList(stash.hotspots),
    surge: null,
  };
}

const startsWith = (item, prefix) => item.SK.startsWith(prefix);
// APPSYNC_JS forbids passing user functions as arguments, so each "latest" is spelled out.
const latestTriage = (items) => items.reduce((best, item) => (best === null || item.record.version > best.record.version ? item : best), null);
const latestAssign = (items) => items.reduce((best, item) => (best === null || item.SK.slice(7) * 1 > best.SK.slice(7) * 1 ? item : best), null);

function triageOf(record) {
  const out = record.output;
  const note = record.overridden_by;
  return {
    version: record.version,
    engine: record.engine,
    modelId: record.model_id ?? null,
    promptVersion: record.prompt_version,
    summaryEn: out.summary_en,
    summaryLocal: out.summary_local,
    rationale: out.rationale ?? null,
    aiGeneratedFields: record.ai_generated_fields ?? [],
    peopleCount: out.people_count,
    peopleCountConfidence: out.people_count_confidence,
    people: (out.people ?? []).map((p) => ({ ageGroup: p.age_group, sex: p.sex, conditions: p.conditions ?? [] })),
    responsive: out.responsive,
    medicalRedFlags: out.medical_red_flags ?? [],
    needs: out.needs ?? [],
    confidence: out.confidence,
    createdAt: record.created_at,
    overriddenBy: note ? note.user_id ?? null : null,
  };
}

function scoreOf(record) {
  const s = record.score_breakdown;
  const inputs = s.inputs ?? {};
  return {
    vulnerability: s.vulnerability,
    cold: s.cold,
    exposure: s.exposure,
    waiting: s.waiting,
    score: s.score,
    level: s.level,
    levelReason: s.level_reason ?? 'score',
    redFlags: s.red_flags ?? [],
    apparentTemperatureC: inputs.apparent_temperature_c ?? null,
    weatherObservedAt: inputs.weather_observed_at ?? null,
  };
}

// The contract for OFFER# and ASSIGN# items belongs to the dispatch lane, which has not
// written them yet: accept the contract's snake_case keys as well as camelCase.
function offerOf(item) {
  const ranking = item.ranking ?? {};
  const pass = item.passReason ?? item.pass_reason;
  return {
    id: item.offerId ?? item.offer_id ?? item.SK,
    volunteerId: item.volunteerId ?? item.volunteer_id,
    volunteerName: item.volunteerName ?? item.volunteerId ?? item.volunteer_id,
    round: item.round ?? 0,
    state: item.state,
    rank: item.rank ?? 0,
    travelTimeS: ranking.travel_time_s ?? ranking.travelTimeS ?? null,
    timeSource: ranking.time_source ?? ranking.timeSource ?? null,
    stockFit: ranking.stock_fit ?? ranking.stockFit ?? null,
    sentAt: item.sentAt ?? item.sent_at,
    expiresAt: item.expiresAt ?? item.expires_at,
    respondedAt: item.respondedAt ?? item.responded_at ?? null,
    passReason: upper(pass, null),
    rankingReasons: ranking,
  };
}

function assignmentOf(item) {
  return {
    volunteerId: item.volunteerId,
    volunteerName: item.volunteerName ?? item.volunteerId,
    claimedAt: item.claimedAt,
    etaS: item.etaS ?? null,
    reachedAt: item.reachedAt ?? null,
    releasedAt: item.releasedAt ?? null,
    releaseReason: item.releaseReason ?? null,
    recommendedShelterId: item.recommendedShelterId ?? null,
  };
}

function reportOf(link, docs) {
  const parts = link.SK.split('#'); // REPORT#<stamp>#<reportId>
  const doc = docs.find((d) => d.reportId === parts[2]);
  return {
    id: parts[2],
    channel: doc ? doc.channel : 'unknown',
    receivedAt: doc ? doc.receivedAt : parts[1],
    // Intake stores the text with phone numbers already replaced by [phone].
    transcriptMasked: doc ? doc.text ?? null : null,
    voiceUrl: null,
    blurredImageUrl: null,
  };
}

export function reportIds(items) {
  return items.filter((item) => startsWith(item, 'REPORT#')).map((item) => item.SK.split('#')[2]).slice(0, 100);
}

export function caseDetail(items, reportDocs) {
  const meta = items.find((item) => item.SK === 'META');
  if (!meta) return null;
  const summary = caseSummary(meta);
  const record = latestTriage(items.filter((item) => startsWith(item, 'TRIAGE#') && item.record));
  const assign = latestAssign(items.filter((item) => startsWith(item, 'ASSIGN#')));
  const place = meta.location;
  return {
    id: summary.id,
    shortRef: summary.shortRef,
    cityId: meta.cityId ?? 'unknown',
    mode: upper(meta.mode, 'REAL'),
    state: summary.state,
    urgencyScore: summary.urgencyScore,
    urgencyLevel: summary.urgencyLevel,
    medicalFlag: summary.medicalFlag,
    location: place
      ? {
          point: geo(place.point),
          address: place.address ?? null,
          landmark: (record && record.record.output.landmark_text) ?? place.landmarkText ?? null,
          zoneId: meta.zoneId ?? null,
          source: place.source ?? null,
        }
      : null,
    peopleSummary: summary.peopleSummary,
    needs: meta.needs ?? [],
    triage: record ? triageOf(record.record) : null,
    scoreBreakdown: record ? scoreOf(record.record) : null,
    reports: items.filter((item) => startsWith(item, 'REPORT#')).map((link) => reportOf(link, reportDocs)),
    offers: items.filter((item) => startsWith(item, 'OFFER#')).map(offerOf),
    assignment: assign ? assignmentOf(assign) : null,
    outcomes: meta.outcomes ?? [],
    cancelReason: meta.cancelReason ?? null,
    mergedInto: meta.mergedInto ?? null,
    parentCaseId: meta.parentCaseId ?? null,
    flags: summary.flags,
    createdAt: meta.createdAt,
    unassignedSince: meta.unassignedSince ?? null,
    closedAt: meta.closedAt ?? null,
    trace: null,
    // Case.timeline has no resolver of its own, so AppSync reads this property.
    timeline: {
      items: items.filter((item) => startsWith(item, 'EVT#')).map((evt) => ({
        at: evt.at,
        actor: evt.actor,
        action: evt.action,
        fromState: evt.fromState ?? null,
        toState: evt.toState ?? null,
        reason: evt.reason ?? null,
        details: { cause: evt.cause ?? null, actorId: evt.actorId ?? null },
      })),
      nextToken: null,
    },
  };
}

export function cityConfig(meta, config) {
  const body = {};
  Object.keys(config).filter((key) => key !== 'PK' && key !== 'SK').forEach((key) => { body[key] = config[key]; });
  return {
    cityId: meta.cityId,
    version: meta.configVersion,
    config: body,
    // Seeded config versions carry no audit fields yet.
    updatedAt: config.updatedAt ?? meta.updatedAt ?? '1970-01-01T00:00:00.000Z',
    updatedBy: config.updatedBy ?? 'seed',
  };
}

export function systemStatus(weather, config, vars, env) {
  const fetched = weather.filter((item) => typeof item.fetchedAt === 'string').map((item) => env.parse(item.fetchedAt));
  const newest = fetched.reduce((best, at) => (best === null || at > best ? at : best), null);
  return {
    timerScale: (config ?? {}).timerScale ?? vars.TIMER_SCALE * 1, // APPSYNC_JS has no Number()
    testingMode: vars.TESTING_MODE === 'true',
    whatsappChannel: vars.WHATSAPP_CHANNEL,
    modelId: vars.MODEL_ID,
    weatherAgeMinutes: newest === null ? null : Math.max(0, Math.floor((env.nowMs - newest) / 60000)),
  };
}

export function asJson(value) {
  return asObject(value);
}
