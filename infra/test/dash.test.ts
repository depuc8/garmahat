import { Template } from "aws-cdk-lib/assertions";
import { expect, test } from "vitest";
import { createApp } from "../bin/garmahat";
import { DASHBOARD_QUERIES } from "../lib/constructs/dash-resolvers";
// The mapping file is plain JS for AppSync; it has no type declarations.
// @ts-expect-error TS7016
import * as map from "../lib/resolvers/dash-map.js";

const template = () => Template.fromJSON(createApp("ap-south-1").synth().getStackByName("Api").template);

test("every dashboard Query field has a Lambda-free pipeline resolver on the core table", () => {
  const t = template();
  const resolvers = Object.values(t.findResources("AWS::AppSync::Resolver")).map((r) => r.Properties);
  for (const field of [...DASHBOARD_QUERIES, "cityConfig"]) {
    const found = resolvers.filter((r) => r.TypeName === "Query" && r.FieldName === field);
    expect(found, field).toHaveLength(1);
    expect(found[0].Kind).toBe("PIPELINE");
    expect(found[0].Runtime.Name).toBe("APPSYNC_JS");
  }
  for (const field of ["publishCaseChange", "publishEntityChange", "publishAlert"]) {
    expect(resolvers.filter((r) => r.TypeName === "Mutation" && r.FieldName === field)).toHaveLength(1);
  }
  // Explicitly allow only the simulator, volunteer, and case trace Lambda sources.
  const sources = t.findResources("AWS::AppSync::DataSource", { Properties: { Type: "AWS_LAMBDA" } });
  expect(Object.values(sources).map(s => s.Properties.Name).sort()).toEqual([
    "CaseTraceSource", "Inject", "IssueLink", "Upload", "VolunteerOffersSource",
  ]);
});

test("systemStatus reads its values from config and the table role only reads", () => {
  const t = template();
  t.hasResourceProperties("AWS::AppSync::GraphQLApi", {
    EnvironmentVariables: { TIMER_SCALE: "1", TESTING_MODE: "false", WHATSAPP_CHANNEL: "sim", MODEL_ID: "stub-llm/1.0" },
  });
  const configRead = t.findResources("AWS::AppSync::FunctionConfiguration", {
    Properties: { Name: "DashCityConfig", DataSourceName: { "Fn::GetAtt": ["SimulatorTable", "Name"] } },
  });
  const configReader = Object.keys(configRead)[0];
  expect(configReader).toBeDefined();
  expect(Object.values(configRead)[0].Properties.Code).toContain("'CONFIG#' + ctx.stash.meta.configVersion");
  const status = Object.values(t.findResources("AWS::AppSync::Resolver", {
    Properties: { TypeName: "Query", FieldName: "systemStatus" },
  }))[0].Properties;
  expect(status.PipelineConfig.Functions).toContainEqual({ "Fn::GetAtt": [configReader, "FunctionId"] });
  for (const policy of Object.values(t.findResources("AWS::IAM::Policy"))) {
    for (const statement of policy.Properties.PolicyDocument.Statement) {
      const actions = [statement.Action].flat() as string[];
      if (actions.includes("dynamodb:Scan")) {
        expect(actions.sort()).toEqual(["dynamodb:BatchGetItem", "dynamodb:GetItem", "dynamodb:Query", "dynamodb:Scan"]);
        expect([statement.Resource].flat()).toHaveLength(3);
      }
    }
  }
});

test("the test-bot user is a coordinator and the group exists", () => {
  const t = template();
  t.hasResourceProperties("AWS::Cognito::UserPoolGroup", { GroupName: "coordinator" });
  t.hasResourceProperties("AWS::CloudFormation::CustomResource", { Groups: ["test-bot", "coordinator"] });
});

test("the publisher may publish case and entity changes", () => {
  const t = template();
  const policies = JSON.stringify(t.findResources("AWS::IAM::Policy"));
  for (const field of ["publishSimMessage", "publishCaseChange", "publishEntityChange"]) {
    expect(policies).toContain(`/types/Mutation/fields/${field}`);
  }
});

const NOW = Date.parse("2026-12-17T20:00:00Z");
const env = { nowMs: NOW, parse: Date.parse };
const caseItem = {
  PK: "CASE#C1", SK: "META", caseId: "C1", shortRef: "GM-0001", cityId: "patna", mode: "real", state: "ESCALATED",
  queueRank: 1, createdAt: "2026-12-17T19:00:00.000000Z", summaryEn: "1 elderly man", flags: [],
  location: { point: { lat: 25.6, lng: 85.1 }, address: "Station Road", source: "map_pin" },
};

test("open cases map to CaseSummary and drills are empty on the core table", () => {
  expect(map.openCases([caseItem, { ...caseItem, mode: "drill" }], "REAL")).toEqual([{
    id: "C1", shortRef: "GM-0001", state: "ESCALATED", urgencyLevel: "CRITICAL", urgencyScore: 0, medicalFlag: false,
    point: { lat: 25.6, lng: 85.1 }, peopleSummary: "1 elderly man", createdAt: "2026-12-17T19:00:00.000000Z",
    escalated: true, assignedVolunteerName: null, flags: [],
  }]);
  expect(map.openCases([caseItem], "DRILL")).toEqual([]);
});

test("case detail joins triage, reports and the timeline, with AWSJSON as objects", () => {
  const record = {
    version: 1, engine: "stub", model_id: null, prompt_version: "triage/1", created_at: "2026-12-17T19:01:00Z",
    ai_generated_fields: ["summary_en"],
    output: {
      summary_en: "Elderly man", summary_local: "बुज़ुर्ग", people_count: 1, people_count_confidence: "high",
      people: [{ age_group: "elderly", sex: "male", conditions: [] }], responsive: "yes", medical_red_flags: [],
      needs: [{ item: "blanket", quantity: 1 }], confidence: 0.8, rationale: "r", landmark_text: "flyover",
    },
    score_breakdown: {
      vulnerability: 20, cold: 10, exposure: 5, waiting: 0, score: 35, level: "MEDIUM",
      inputs: { apparent_temperature_c: 6.5, weather_observed_at: "2026-12-17T18:00:00Z" },
    },
  };
  const items = [
    { PK: "CASE#C1", SK: "EVT#2026-12-17T19:00:00Z#E1", at: "2026-12-17T19:00:00Z", actor: "reporter", action: "case.created", toState: "NEW", fromState: null },
    caseItem,
    { PK: "CASE#C1", SK: "REPORT#2026-12-17T19:00:00Z#R1", reportId: "R1" },
    { PK: "CASE#C1", SK: "TRIAGE#1", record },
    { PK: "CASE#C1", SK: "TRIAGE#2", record: { ...record, version: 2, engine: "keyword_fallback" } },
  ];
  const detail = map.caseDetail(items, [{ reportId: "R1", channel: "sim", receivedAt: "2026-12-17T19:00:00Z", text: "help [phone]" }]);
  expect(detail.triage.version).toBe(2);
  expect(detail.triage.engine).toBe("keyword_fallback");
  expect(detail.scoreBreakdown).toMatchObject({ level: "MEDIUM", levelReason: "score", apparentTemperatureC: 6.5 });
  expect(detail.location).toEqual({ point: { lat: 25.6, lng: 85.1 }, address: "Station Road", landmark: "flyover", zoneId: null, source: "map_pin" });
  expect(detail.reports).toEqual([{ id: "R1", channel: "sim", receivedAt: "2026-12-17T19:00:00Z", transcriptMasked: "help [phone]", voiceUrl: null, blurredImageUrl: null }]);
  expect(detail.timeline.items[0].details).toEqual({ cause: null, actorId: null });
  expect(detail.assignment).toBeNull();
  expect(map.caseDetail([], [])).toBeNull();
  expect(map.reportIds(items)).toEqual(["R1"]);
});

test("volunteer status follows duty, active case and position age", () => {
  const base = {
    PK: "VOL#V1", volunteerId: "V1", name: "Aman", active: true, onDuty: true, channel: "sim", travelMode: "WALKING",
    lastPos: { lat: 25.6, lng: 85.1 }, lastPosAt: "2026-12-17T19:50:00Z", positionSource: "test_pin", bag: { blanket: 2 },
  };
  expect(map.volunteerOf(base, env)).toMatchObject({ status: "FREE", channel: "WHATSAPP", positionSource: "TEST_PIN", bag: [{ item: "blanket", quantity: 2 }] });
  expect(map.volunteerOf({ ...base, activeCaseId: "C1" }, env).status).toBe("BUSY");
  expect(map.volunteerOf({ ...base, lastPosAt: "2026-12-17T19:30:00Z" }, env).status).toBe("STALE");
  expect(map.volunteerOf({ ...base, onDuty: false }, env).status).toBe("OFF_DUTY");
});

test("shelter freshness and systemStatus weather age", () => {
  const shelter = { PK: "SHELTER#S1", id: "S1", name: "N", type: "WOMEN", location: { lat: 1, lng: 2 }, capacity: 12, freeBeds: 3, bedsUpdatedAt: "2026-12-17T15:00:00Z", active: true };
  expect(map.shelterList([shelter, { ...shelter, location: undefined }], env)).toHaveLength(1);
  expect(map.shelterOf(shelter, env).fresh).toBe(false);
  expect(map.shelterOf({ ...shelter, bedsUpdatedAt: "2026-12-17T18:00:00Z" }, env).fresh).toBe(true);
  expect(map.shelterOf(shelter, env).hasCaretaker).toBe(false);
  expect(map.shelterOf({ ...shelter, caretakerParty: { id: "p1" } }, env).hasCaretaker).toBe(true);
  const vars = { TIMER_SCALE: "1", TESTING_MODE: "false", WHATSAPP_CHANNEL: "sim", MODEL_ID: "stub-llm/1.0" };
  expect(map.systemStatus([{ fetchedAt: "2026-12-17T19:30:00Z" }, { fetchedAt: "2026-12-17T19:15:00Z" }], { timerScale: 0.1 }, vars, env)).toEqual({
    timerScale: 0.1, testingMode: false, whatsappChannel: "sim", modelId: "stub-llm/1.0", weatherAgeMinutes: 30,
  });
  expect(map.systemStatus([], {}, vars, env)).toMatchObject({ timerScale: 1, weatherAgeMinutes: null });
  expect(map.systemStatus([], null, vars, env).timerScale).toBe(1);
});

test("city config drops table keys and keeps the version", () => {
  expect(map.cityConfig({ cityId: "patna", configVersion: 2 }, { PK: "CITY#patna", SK: "CONFIG#2", timerScale: 1 })).toEqual({
    cityId: "patna", version: 2, config: { timerScale: 1 }, updatedAt: "1970-01-01T00:00:00.000Z", updatedBy: "seed",
  });
});

test("assignCase invokes the restricted claim Lambda before reading the updated Case", () => {
  const t = template();
  const [resolver] = Object.values(t.findResources("AWS::AppSync::Resolver", {
    Properties: { TypeName: "Mutation", FieldName: "assignCase", Kind: "PIPELINE" },
  }));
  const stages = t.findResources("AWS::AppSync::FunctionConfiguration");
  const pipeline = resolver.Properties.PipelineConfig.Functions.map(
    (ref: { "Fn::GetAtt": string[] }) => stages[ref["Fn::GetAtt"][0]].Properties,
  );
  expect(pipeline.map((step: { Name: string }) => step.Name)).toEqual(["DashAssignCase", "DashCase", "DashCaseReports"]);
  expect(resolver.Properties.Code).toContain("caseDetail(ctx.stash.items, ctx.stash.reportDocs)");
  expect(pipeline[0].Code).toContain("util.error(ctx.result.error");
  const [source] = Object.values(t.findResources("AWS::AppSync::DataSource", {
    Properties: { Name: pipeline[0].DataSourceName, Type: "AWS_LAMBDA" },
  }));
  const id = source.Properties.LambdaConfig.LambdaFunctionArn["Fn::GetAtt"][0];
  const fn = t.findResources("AWS::Lambda::Function")[id].Properties;
  expect(fn.Handler).toBe("garmahat.handlers.volunteer.handler");
  const role = fn.Role["Fn::GetAtt"][0];
  const statements = Object.values(t.findResources("AWS::IAM::Policy"))
    .filter(p => p.Properties.Roles.some((r: { Ref: string }) => r.Ref === role))
    .flatMap(p => p.Properties.PolicyDocument.Statement)
    .filter(s => [s.Action].flat().some(a => a.startsWith("dynamodb:")));
  expect(statements.length).toBeGreaterThan(0);
  for (const s of statements) {
    expect(JSON.stringify(s.Resource)).not.toContain("*");
    if ([s.Action].flat().includes("dynamodb:UpdateItem")) {
      expect(s.Condition["ForAllValues:StringLike"]["dynamodb:LeadingKeys"]).toEqual(
        expect.arrayContaining(["CASE#*", "VOL#*"]),
      );
    }
  }
});
