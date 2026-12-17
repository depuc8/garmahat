import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { buildSchema, parse, validate } from "graphql";
import {
  MARK_REACHED_MUTATION, ME_QUERY, ON_MY_EVENTS_SUBSCRIPTION, RECORD_OUTCOME_MUTATION, RELEASE_CASE_MUTATION,
  RESPOND_TO_OFFER_MUTATION, SET_DUTY_MUTATION, UPDATE_POSITION_MUTATION,
} from "./operations";

const schemaPath = fileURLToPath(new URL("../../../../contracts/graphql/schema.graphql", import.meta.url));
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

describe("volunteer operations vs contracts/graphql/schema.graphql", () => {
  it.each([
    ["Me", ME_QUERY], ["SetDuty", SET_DUTY_MUTATION], ["UpdatePosition", UPDATE_POSITION_MUTATION],
    ["RespondToOffer", RESPOND_TO_OFFER_MUTATION], ["MarkReached", MARK_REACHED_MUTATION],
    ["RecordOutcome", RECORD_OUTCOME_MUTATION], ["ReleaseCase", RELEASE_CASE_MUTATION], ["OnMyEvents", ON_MY_EVENTS_SUBSCRIPTION],
  ])("%s is valid", (_name, doc) => {
    expect(validate(schema, parse(doc)).map((e) => e.message)).toEqual([]);
  });

  it("offers every OutcomeCode the schema defines", async () => {
    const { OUTCOME_CODES } = await import("./format");
    const enumType = schema.getType("OutcomeCode");
    const values = enumType && "getValues" in enumType ? enumType.getValues().map((v) => v.name) : [];
    expect([...OUTCOME_CODES].sort()).toEqual([...values].sort());
  });
});
