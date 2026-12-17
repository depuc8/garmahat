import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { buildSchema, parse, validate } from "graphql";
import { setupServer } from "msw/node";
import {
  ADD_CASE_NOTE_MUTATION, PROMPT_BEDS_MUTATION, ASSIGN_CASE_MUTATION, SET_URGENCY_MUTATION, CASE_QUERY, DashboardClient, MAP_SNAPSHOT_QUERY, ON_ALERT_SUBSCRIPTION, ON_CASE_CHANGE_SUBSCRIPTION, OPEN_CASES_QUERY,
  SHELTERS_QUERY, SYSTEM_STATUS_QUERY, VOLUNTEERS_QUERY, type Alert, type CaseChange, type CaseSummary, type OfferState,
} from "@garmahat/shared";
import { SEED_CASES, VOLUNTEERS, SHELTERS } from "./dashData";
import { dashSubscribe, resetDash, startScenario } from "./dashStore";
import { handlers } from "./handlers";

const schemaPath = fileURLToPath(new URL("../../../../../contracts/graphql/schema.graphql", import.meta.url));
// AppSync scalars and directives are not part of the SDL file; declare them for validation only.
const PRELUDE = `
scalar AWSDateTime
scalar AWSDate
scalar AWSJSON
scalar AWSPhone
directive @aws_cognito_user_pools(cognito_groups: [String!]) on OBJECT | FIELD_DEFINITION
directive @aws_iam on OBJECT | FIELD_DEFINITION
directive @aws_subscribe(mutations: [String!]) on FIELD_DEFINITION
`;
const schema = buildSchema(PRELUDE + readFileSync(schemaPath, "utf8"));

describe("dashboard operations vs contracts/graphql/schema.graphql", () => {
  it.each([
    ["OpenCases", OPEN_CASES_QUERY], ["MapSnapshot", MAP_SNAPSHOT_QUERY], ["CaseDetail", CASE_QUERY],
    ["Volunteers", VOLUNTEERS_QUERY], ["Shelters", SHELTERS_QUERY], ["SystemStatus", SYSTEM_STATUS_QUERY],
    ["AssignCase", ASSIGN_CASE_MUTATION], ["SetUrgency", SET_URGENCY_MUTATION], ["AddCaseNote", ADD_CASE_NOTE_MUTATION], ["PromptBeds", PROMPT_BEDS_MUTATION],
    ["OnCaseChange", ON_CASE_CHANGE_SUBSCRIPTION], ["OnAlert", ON_ALERT_SUBSCRIPTION],
  ])("%s is valid", (_name, doc) => {
    expect(validate(schema, parse(doc)).map((e) => e.message)).toEqual([]);
  });
});

const server = setupServer(...handlers);
beforeAll(() => server.listen({ onUnhandledFrame: "error" }));
afterEach(() => { resetDash(); vi.useRealTimers(); });
afterAll(() => server.close());
const client = () => new DashboardClient({ endpoint: "http://localhost/graphql", subscribe: dashSubscribe });

describe("dashboard mocks", () => {
  it("serves the Patna scenario", async () => {
    const c = client();
    const snap = await c.mapSnapshot("patna", "REAL");
    expect(snap.cases.length).toBeGreaterThanOrEqual(4);
    expect(snap.cases.length).toBeLessThanOrEqual(6);
    expect(new Set(snap.cases.map((x) => x.state)).size).toBeGreaterThanOrEqual(5);
    expect(snap.volunteers).toHaveLength(5);
    expect(snap.shelters).toHaveLength(2);
    expect(await c.openCases("patna", "REAL")).toHaveLength(snap.cases.length);
    expect(await c.volunteers("patna", true)).toHaveLength(5);
    expect(await c.shelters("patna")).toEqual(SHELTERS);
    const status = await c.systemStatus("patna");
    expect(status.modelId).toBe("stub-llm/1.0");
    expect(status.timerScale).toBe(1);
  });

  it("returns case detail with timeline and covers every offer state", async () => {
    const c = client();
    const seen = new Set<OfferState>();
    for (const seed of SEED_CASES) {
      const detail = await c.caseById(seed.id);
      expect(detail?.timeline.items.length).toBeGreaterThan(0);
      detail?.offers.forEach((o) => seen.add(o.state));
    }
    expect([...seen].sort()).toEqual(["ACCEPTED", "EXPIRED", "LOST_RACE", "PASSED", "PENDING", "WITHDRAWN"]);
    expect(await c.caseById("nope")).toBeNull();
  });

  it("uses only the fake phone range and no digits runs in transcripts", () => {
    for (const s of SEED_CASES) for (const r of s.reports) expect(r.transcriptMasked ?? "").not.toMatch(/\d{5,}/);
    expect(JSON.stringify([SEED_CASES, VOLUNTEERS, SHELTERS])).not.toMatch(/\+91(?! 00000 0)/);
  });

  it("moves one case through states on a timer and alerts on escalation", async () => {
    vi.useFakeTimers();
    const c = client();
    const changes: CaseChange[] = [];
    const alerts: Alert[] = [];
    c.onCaseChange("patna", "REAL", (x) => changes.push(x));
    c.onAlert("patna", "REAL", (a) => alerts.push(a));
    const stop = startScenario(1000);
    await vi.advanceTimersByTimeAsync(2000);
    expect(changes.map((x) => (JSON.parse(x.summary) as CaseSummary).state)).toEqual(["DISPATCHING", "ESCALATED"]);
    expect(alerts).toHaveLength(1);
    expect(alerts[0]).toMatchObject({ kind: "ESCALATION", sound: true });
    await vi.advanceTimersByTimeAsync(3000);
    expect(changes.at(-1)).toMatchObject({ removed: true });
    stop();
  });
});
