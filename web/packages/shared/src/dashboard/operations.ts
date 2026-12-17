// Dashboard operations. Field selections follow contracts/graphql/schema.graphql;
// dashboard/operations.test.ts validates every document against that schema.

const CASE_SUMMARY = `id shortRef state urgencyLevel urgencyScore medicalFlag point { lat lng } peopleSummary createdAt escalated assignedVolunteerName flags`;
const VOLUNTEER = `id name zones travelMode languages vettingStatus optIn drillOptIn active onDuty status channel
  position { lat lng } positionSource positionAt bag { item quantity } activeCaseId assignmentsTonight`;
const SHELTER = `id name type point { lat lng } capacity freeBeds bedsUpdatedAt fresh openingHours active`;

export const OPEN_CASES_QUERY = /* GraphQL */ `
  query OpenCases($cityId: ID!, $mode: Mode!) { openCases(cityId: $cityId, mode: $mode) { ${CASE_SUMMARY} } }
`;
export const MAP_SNAPSHOT_QUERY = /* GraphQL */ `
  query MapSnapshot($cityId: ID!, $mode: Mode!) {
    mapSnapshot(cityId: $cityId, mode: $mode) {
      cases { ${CASE_SUMMARY} }
      volunteers { ${VOLUNTEER} }
      shelters { ${SHELTER} }
      collectionPoints { id name point { lat lng } hours stock { item quantity } reserved { item quantity } }
      hotspots { id point { lat lng } radiusM weight source lastSeen }
      surge { active since trigger forecastMinC }
    }
  }
`;
export const CASE_QUERY = /* GraphQL */ `
  query CaseDetail($id: ID, $shortRef: String, $timelineLimit: Int) {
    case(id: $id, shortRef: $shortRef) {
      id shortRef cityId mode state urgencyScore urgencyLevel medicalFlag
      location { point { lat lng } address landmark zoneId source }
      peopleSummary needs { item quantity }
      triage {
        version engine modelId promptVersion summaryEn summaryLocal rationale aiGeneratedFields peopleCount
        peopleCountConfidence people { ageGroup sex conditions } responsive medicalRedFlags needs { item quantity }
        confidence createdAt overriddenBy
      }
      scoreBreakdown {
        vulnerability cold exposure waiting score level levelReason redFlags apparentTemperatureC weatherObservedAt
      }
      reports { id channel receivedAt transcriptMasked voiceUrl blurredImageUrl }
      offers {
        id volunteerId volunteerName round state rank travelTimeS timeSource stockFit sentAt expiresAt respondedAt
        passReason rankingReasons
      }
      assignment {
        volunteerId volunteerName claimedAt etaS reachedAt releasedAt releaseReason recommendedShelterId
      }
      outcomes cancelReason mergedInto parentCaseId flags createdAt unassignedSince closedAt
      timeline(limit: $timelineLimit) { items { at actor action fromState toState reason details } nextToken }
    }
  }
`;
export const VOLUNTEERS_QUERY = /* GraphQL */ `
  query Volunteers($cityId: ID!, $onDutyOnly: Boolean) { volunteers(cityId: $cityId, onDutyOnly: $onDutyOnly) { ${VOLUNTEER} } }
`;
export const SHELTERS_QUERY = /* GraphQL */ `
  query Shelters($cityId: ID!) { shelters(cityId: $cityId) { ${SHELTER} } }
`;
export const SYSTEM_STATUS_QUERY = /* GraphQL */ `
  query SystemStatus($cityId: ID!) {
    systemStatus(cityId: $cityId) { timerScale testingMode whatsappChannel modelId weatherAgeMinutes }
  }
`;
export const ON_CASE_CHANGE_SUBSCRIPTION = /* GraphQL */ `
  subscription OnCaseChange($cityId: ID!, $mode: Mode!) {
    onCaseChange(cityId: $cityId, mode: $mode) { cityId mode caseId version removed summary }
  }
`;
export const ON_ALERT_SUBSCRIPTION = /* GraphQL */ `
  subscription OnAlert($cityId: ID!, $mode: Mode!) {
    onAlert(cityId: $cityId, mode: $mode) { cityId mode id kind caseId message at sound }
  }
`;
