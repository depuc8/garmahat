// Dashboard operations. Field selections follow contracts/graphql/schema.graphql;
// dashboard/operations.test.ts validates every document against that schema.

const CASE_SUMMARY = `id shortRef state urgencyLevel urgencyScore medicalFlag point { lat lng } peopleSummary createdAt escalated assignedVolunteerName flags`;
const VOLUNTEER = `id name zones travelMode languages vettingStatus optIn drillOptIn active onDuty status channel
  position { lat lng } positionSource positionAt bag { item quantity } activeCaseId assignmentsTonight`;
const SHELTER = `id name type point { lat lng } capacity freeBeds bedsUpdatedAt fresh openingHours active hasCaretaker`;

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
const caseFields = (limit: string): string => `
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
      trace { executionArn executionConsoleUrl logsInsightsUrl triageRecord transcriptUrl }
      timeline(limit: ${limit}) { items { at actor action fromState toState reason details } nextToken }
`;

export const CASE_QUERY = /* GraphQL */ `
  query CaseDetail($id: ID, $shortRef: String, $timelineLimit: Int) {
    case(id: $id, shortRef: $shortRef) {${caseFields("$timelineLimit")}    }
  }
`;
export const ASSIGN_CASE_MUTATION = /* GraphQL */ `
  mutation AssignCase($caseId: ID!, $volunteerId: ID!, $reason: String!) {
    assignCase(caseId: $caseId, volunteerId: $volunteerId, reason: $reason) {${caseFields("100")}    }
  }
`;
export const SET_URGENCY_MUTATION = /* GraphQL */ `
  mutation SetUrgency($caseId: ID!, $level: UrgencyLevel!, $reason: String!) {
    setUrgency(caseId: $caseId, level: $level, reason: $reason) {${caseFields("100")}    }
  }
`;
export const ADD_CASE_NOTE_MUTATION = /* GraphQL */ `
  mutation AddCaseNote($caseId: ID!, $note: String!) {
    addCaseNote(caseId: $caseId, note: $note) { at actor action fromState toState reason details }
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

export const PROMPT_BEDS_MUTATION = /* GraphQL */ `
  mutation PromptBeds($shelterId: ID!) { promptBeds(shelterId: $shelterId) }
`;

export const ISSUE_VOLUNTEER_LINK_MUTATION = /* GraphQL */ `
  mutation IssueVolunteerLink($volunteerId: ID!) { issueVolunteerLink(volunteerId: $volunteerId) { volunteerId url expiresAt } }
`;
