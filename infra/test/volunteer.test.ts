import { Match, Template } from "aws-cdk-lib/assertions";
import { expect, test } from "vitest";
import { createApp } from "../bin/garmahat";
// The mapping files are plain JS for AppSync; they have no type declarations.
// @ts-expect-error TS7016
import * as dash from "../lib/resolvers/dash-map.js";
// @ts-expect-error TS7016
import * as vol from "../lib/resolvers/vol-map.js";

const template = () => Template.fromJSON(createApp("ap-south-1").synth().getStackByName("Api").template);
const text = (value: unknown) => JSON.stringify(value);

test("the volunteer pool has no password flows, no self sign-up and a CUSTOM_AUTH client", () => {
  const t = template();
  const pools = t.findResources("AWS::Cognito::UserPool");
  const volunteerPool = Object.entries(pools).find(([, p]) => p.Properties.LambdaConfig)!;
  expect(volunteerPool[1].Properties.AdminCreateUserConfig).toEqual({ AllowAdminCreateUserOnly: true });
  expect(Object.keys(volunteerPool[1].Properties.LambdaConfig).sort()).toEqual(
    ["CreateAuthChallenge", "DefineAuthChallenge", "VerifyAuthChallengeResponse"],
  );
  const clients = Object.values(t.findResources("AWS::Cognito::UserPoolClient"))
    .filter((c) => text(c.Properties.UserPoolId).includes(volunteerPool[0]));
  expect(clients).toHaveLength(1);
  const props = clients[0].Properties;
  expect([...props.ExplicitAuthFlows].sort()).toEqual(["ALLOW_CUSTOM_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"]);
  expect(props.GenerateSecret).toBe(false);
  expect(props.RefreshTokenValidity).toBe(840); // 14 hours in minutes
  expect(props.TokenValidityUnits.RefreshToken).toBe("minutes");
  t.hasResourceProperties("AWS::Cognito::UserPoolGroup", { GroupName: "volunteer" });
});

test("AppSync accepts the volunteer pool as an additional mode beside IAM", () => {
  template().hasResourceProperties("AWS::AppSync::GraphQLApi", {
    AuthenticationType: "AMAZON_COGNITO_USER_POOLS",
    AdditionalAuthenticationProviders: [
      { AuthenticationType: "AWS_IAM" },
      { AuthenticationType: "AMAZON_COGNITO_USER_POOLS", UserPoolConfig: Match.objectLike({ AwsRegion: Match.anyValue() }) },
    ],
  });
});

test("auth Lambdas are small, unreserved and least-privileged", () => {
  const t = template();
  const functions = t.findResources("AWS::Lambda::Function");
  const byHandler = (h: string) => Object.entries(functions).find(([, f]) => f.Properties.Handler === h)!;
  const [, triggers] = byHandler("garmahat.handlers.auth_triggers.handler");
  expect(triggers.Properties.MemorySize).toBe(256);
  expect(triggers.Properties.Timeout).toBe(5);
  const [issueId, issue] = byHandler("garmahat.handlers.issue_volunteer_link.handler");
  expect(issue.Properties.Environment.Variables.VOLUNTEER_BASE_URL).toBe("https://main.d2lai7t6jdi97c.amplifyapp.com/v/");
  for (const fn of Object.values(functions)) expect(fn.Properties).not.toHaveProperty("ReservedConcurrentExecutions");

  const statements = (id: string) => {
    const role = functions[id].Properties.Role["Fn::GetAtt"][0];
    return Object.values(t.findResources("AWS::IAM::Policy"))
      .filter((p) => p.Properties.Roles.some((r: { Ref: string }) => r.Ref === role))
      .flatMap((p) => p.Properties.PolicyDocument.Statement);
  };
  const triggerId = byHandler("garmahat.handlers.auth_triggers.handler")[0];
  const triggerActions = statements(triggerId).flatMap((s) => [s.Action].flat());
  expect(triggerActions.filter((a: string) => a.startsWith("dynamodb:")).sort()).toEqual(["dynamodb:DeleteItem", "dynamodb:GetItem"]);
  expect(triggerActions.some((a: string) => a.startsWith("cognito-idp:"))).toBe(false);
  const issueActions = statements(issueId).flatMap((s) => [s.Action].flat());
  expect(issueActions.filter((a: string) => a.startsWith("cognito-idp:")).sort()).toEqual([
    "cognito-idp:AdminAddUserToGroup", "cognito-idp:AdminCreateUser", "cognito-idp:AdminSetUserPassword",
  ]);
  expect(issueActions).not.toContain("dynamodb:DeleteItem");
});

test("no wildcard resource on DynamoDB, KMS or Cognito in any policy", () => {
  const t = template();
  for (const policy of Object.values(t.findResources("AWS::IAM::Policy"))) {
    for (const statement of policy.Properties.PolicyDocument.Statement) {
      const actions = [statement.Action].flat() as string[];
      if (!actions.some((a) => /^(dynamodb|kms|cognito-idp):/.test(a))) continue;
      for (const resource of [statement.Resource].flat()) expect(text(resource)).not.toBe('"*"');
      // dynamodb: the table or an index of it, never a pattern
      if (actions.some((a) => a.startsWith("dynamodb:"))) {
        for (const resource of [statement.Resource].flat()) expect(text(resource)).not.toContain("*");
      }
    }
  }
});

test("the volunteer resolvers exist, are keyed by identity and write only VOL# items", () => {
  const t = template();
  const resolvers = Object.values(t.findResources("AWS::AppSync::Resolver")).map((r) => r.Properties);
  for (const [type, field] of [["Query", "me"], ["Mutation", "setDuty"], ["Mutation", "updatePosition"], ["Mutation", "issueVolunteerLink"]]) {
    expect(resolvers.filter((r) => r.TypeName === type && r.FieldName === field), field).toHaveLength(1);
  }
  const code = Object.values(t.findResources("AWS::AppSync::Resolver"))
    .map((r) => r.Properties).filter((r) => ["me", "updatePosition"].includes(r.FieldName)).map((r) => r.Code as string);
  for (const source of code) {
    expect(source).toContain("ctx.identity.username");
    expect(source).not.toMatch(/ctx\.args\.(volunteerId|id)\b/);
    expect(source.replace(/\/\/.*$/gm, "")).not.toMatch(/\bNumber\(/);
    expect(source).not.toMatch(/\bnew Date|\btry \{|\bwhile \(/);
  }
  t.hasResourceProperties("AWS::IAM::Policy", {
    PolicyDocument: { Statement: Match.arrayWith([Match.objectLike({
      Action: ["dynamodb:GetItem", "dynamodb:UpdateItem"],
      Condition: { "ForAllValues:StringLike": { "dynamodb:LeadingKeys": ["VOL#*"] } },
    })]) },
  });
});

test("geohash7 matches the seed's value", () => {
  expect(vol.geohash7(25.6021, 85.1392)).toBe("tus99ks");
  expect(vol.geohash7(0, 0)).toBe("s000000");
});

const NOW = "2026-12-17T20:00:00Z";
const item = { PK: "VOL#V1", SK: "META", cityId: "patna", zones: ["z03"], active: true, onDuty: false, name: "Asha", version: 3, activeCount: 0 };

test("setDuty on sets the duty index, position, bag and version; off removes the index", () => {
  const on = vol.dutyUpdate({
    onDuty: true, position: { lat: 25.6, lng: 85.1 }, travelMode: "CAR", bag: [{ item: "blanket", quantity: 2 }],
  }, item, "V1", NOW);
  expect(on.values).toMatchObject({
    ":on": true, ":gpk": "ONDUTY#patna", ":gsk": "z03#V1", ":travelMode": "CAR", ":bag": { blanket: 2 },
    ":lastPos": { lat: 25.6, lng: 85.1 }, ":lastPosAt": NOW, ":positionSource": "map_pin",
  });
  expect(on.expression).toMatch(/ADD #version :one$/);
  expect(on.condition.expression).toContain("#active = :true");
  const off = vol.dutyUpdate({ onDuty: false }, item, "V1", NOW);
  expect(off.expression).toContain("REMOVE #gpk, #gsk");
  expect(off.condition.expressionValues).toBeUndefined();
  // Every placeholder is used exactly where expected, or DynamoDB rejects the request.
  for (const plan of [on, off]) {
    for (const name of Object.keys(plan.names)) expect(plan.expression).toContain(name);
    for (const value of Object.keys(plan.values)) expect(plan.expression).toContain(value);
  }
});

test("updatePosition keeps the fields the dashboard reads", () => {
  const plan = vol.positionUpdate({ position: { lat: 25.6, lng: 85.1 }, accuracyM: 12, source: "GPS" }, NOW);
  expect(plan.values).toMatchObject({ ":positionSource": "gps", ":accuracy": 12, ":geohash": vol.geohash7(25.6, 85.1) });
  const noAccuracy = vol.positionUpdate({ position: { lat: 25.6, lng: 85.1 }, source: "MAP_PIN" }, NOW);
  expect(noAccuracy.expression).toContain("REMOVE #accuracy");
  const updated = { ...item, onDuty: true, lastPos: { lat: 25.6, lng: 85.1 }, lastPosAt: NOW, positionSource: "gps" };
  const self = vol.selfView(dash.volunteerOf(updated, { nowMs: Date.parse(NOW), parse: Date.parse }));
  expect(self.volunteer).toMatchObject({
    id: "V1", status: "FREE", position: { lat: 25.6, lng: 85.1 }, positionSource: "GPS", positionAt: NOW,
  });
  expect(self).toMatchObject({ activeCase: null, pendingOffers: [], activePickup: null });
  expect(dash.volunteerOf(updated, { nowMs: Date.parse(NOW), parse: Date.parse })).toEqual(self.volunteer);
});

test("input validation rejects bad points and bags", () => {
  expect(vol.validPoint({ lat: 91, lng: 0 })).toBe(false);
  expect(vol.validPoint({ lat: 25, lng: 181 })).toBe(false);
  expect(vol.validPoint({ lat: 25, lng: 85 })).toBe(true);
  expect(vol.bagMap([{ item: "blanket", quantity: -1 }])).toBeNull();
  expect(vol.bagMap([{ item: "", quantity: 1 }])).toBeNull();
  expect(vol.bagMap([{ item: "blanket", quantity: 3 }])).toEqual({ blanket: 3 });
});

test("offer fields use the shared service and can invoke only the signal and messenger functions", () => {
  const t = template();
  const [fn] = Object.values(t.findResources("AWS::Lambda::Function", {
    Properties: { Handler: "garmahat.handlers.volunteer.handler" },
  }));
  const env = fn.Properties.Environment.Variables;
  const role = fn.Properties.Role["Fn::GetAtt"][0];
  const statements = Object.values(t.findResources("AWS::IAM::Policy", { Properties: { Roles: [{ Ref: role }] } }))
    .flatMap(p => p.Properties.PolicyDocument.Statement);
  expect(statements.filter(s => s.Action === "lambda:InvokeFunction").map(s => s.Resource))
    .toEqual([env.MESSENGER_ARN, env.CASE_SIGNAL_ARN]);
  expect(text(statements)).not.toContain("states:");
  expect(text(statements)).toContain("/index/GSI4");
  expect(statements.find(s => text(s).includes("HOLDER#VOL#*"))?.Action).toBe("dynamodb:PutItem");
  for (const field of ["respondToOffer", "markReached", "recordOutcome", "pendingOffers", "activeCase"]) {
    t.hasResourceProperties("AWS::AppSync::Resolver", {
      FieldName: field, TypeName: ["respondToOffer", "markReached", "recordOutcome"].includes(field) ? "Mutation" : "VolunteerSelf",
      DataSourceName: "VolunteerOffersSource",
    });
  }
});
