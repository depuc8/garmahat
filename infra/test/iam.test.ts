import { Template } from "aws-cdk-lib/assertions";
import { beforeAll, expect, it } from "vitest";
import { createApp } from "../bin/garmahat";

interface Statement {
  Action?: string | string[];
  NotAction?: string | string[];
  Effect: string;
  Resource?: unknown;
  NotResource?: unknown;
  Condition?: { StringEquals?: Record<string, unknown> };
}

interface Document {
  Statement: Statement | Statement[];
}

interface Policy {
  PolicyName?: string;
  PolicyDocument: Document;
}

const wildcardActions = new Map<string, string>([
  ["xray:puttracesegments", "Trace segments have no IAM resource type."],
  ["xray:puttelemetryrecords", "Trace telemetry has no IAM resource type."],
  ["xray:getsamplingrules", "Reading sampling rules has no IAM resource type."],
  ["xray:getsamplingtargets", "Sampling quotas have no IAM resource type."],
  ["states:sendtasksuccess", "Task-token callbacks have no IAM resource type."],
  ["transcribe:starttranscriptionjob", "Starting batch jobs has no IAM resource type."],
  ["transcribe:gettranscriptionjob", "Polling batch jobs has no IAM resource type."],
  ["polly:synthesizespeech", "Synthesizing speech has no IAM resource type."],
]);

const retentionPolicy = "Api/LogRetentionaae0aa3c5b4d4f87b02d85b201efdd8aServiceRoleDefaultPolicyADDA7DEB";
const retentionActions = new Set(["logs:putretentionpolicy", "logs:deleteretentionpolicy"]);
const findings: string[] = [];
const retentionFindings: string[] = [];

function inspect(name: string, policy: Policy) {
  for (const statement of [policy.PolicyDocument.Statement].flat()) {
    if ([statement.Action, statement.NotAction].flat().includes("*")) {
      findings.push(`${name} has an unrestricted action (*)`);
    }
    if (statement.Effect !== "Allow") continue;
    if (statement.NotAction !== undefined) findings.push(`${name} allows NotAction`);
    if (![statement.Resource].flat().includes("*") && statement.NotResource === undefined) continue;
    for (const action of [statement.Action ?? []].flat()) {
      const normalized = action.toLowerCase();
      if (wildcardActions.has(normalized)) continue;
      if (normalized === "cloudwatch:putmetricdata" &&
          statement.Condition?.StringEquals?.["cloudwatch:namespace"] === "Garmahat") {
        // Publishing metrics has no IAM resource type. Require the Garmahat namespace.
        continue;
      }
      const finding = `${name} allows ${action} on unrestricted resources`;
      if (name === retentionPolicy && retentionActions.has(normalized)) {
        retentionFindings.push(finding);
      } else {
        findings.push(finding);
      }
    }
  }
}

beforeAll(() => {
  for (const stack of createApp("ap-south-1").synth().stacks) {
    const template = Template.fromJSON(stack.template);
    for (const type of ["AWS::IAM::Policy", "AWS::IAM::RolePolicy", "AWS::IAM::ManagedPolicy"]) {
      for (const [id, resource] of Object.entries(template.findResources(type))) {
        inspect(`${stack.stackName}/${id}`, resource.Properties as Policy);
      }
    }
    for (const [id, resource] of Object.entries(template.findResources("AWS::IAM::Role"))) {
      for (const policy of (resource.Properties.Policies ?? []) as Policy[]) {
        inspect(`${stack.stackName}/${id}/${policy.PolicyName}`, policy);
      }
    }
  }
}, 60_000);

it("scopes IAM grants in every synthesized stack", () => {
  expect(findings).toEqual([]);
});

// TODO(ApiStack/SimulatorApi): migrate the CDK LogRetention provider to scoped log-group access.
it.fails("scopes the CDK AppSync log retention grants", () => {
  expect(retentionFindings).toEqual([]);
});
