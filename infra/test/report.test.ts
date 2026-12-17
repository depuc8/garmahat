import { Match, Template } from "aws-cdk-lib/assertions";
import { expect, test } from "vitest";
import { createApp } from "../bin/garmahat";
import { dev } from "../config/dev";

test("public report routes use a regional throttled API with validators and scoped data access", () => {
  const assembly = createApp().synth();
  const template = Template.fromJSON(assembly.getStackByName("Api").template);
  template.hasOutput("ReportApiUrl", {});
  template.hasResourceProperties("AWS::ApiGateway::RestApi", { EndpointConfiguration: { Types: ["REGIONAL"] } });
  template.hasResourceProperties("AWS::ApiGateway::Stage", {
    MethodSettings: [{ HttpMethod: "*", ResourcePath: "/*", ThrottlingBurstLimit: 20, ThrottlingRateLimit: 10 }],
  });
  template.hasResourceProperties("AWS::ApiGateway::RequestValidator", {
    ValidateRequestBody: true, ValidateRequestParameters: true,
  });
  template.resourceCountIs("AWS::ApiGateway::Model", 3);
  template.resourcePropertiesCountIs("AWS::ApiGateway::Method", { RequestValidatorId: Match.anyValue() }, 10);
  const fn = Object.values(template.findResources("AWS::Lambda::Function", {
    Properties: { Handler: "garmahat.handlers.report_api.handler" },
  }));
  expect(fn).toHaveLength(1);
  const origins = JSON.stringify(fn[0].Properties.Environment.Variables.REPORT_ORIGINS);
  expect(origins).toContain("Fn::ImportValue");
  for (const origin of dev.simMediaOrigins) expect(origins).toContain(origin);
  const statements = Object.values(template.findResources("AWS::IAM::Policy", {
    Properties: { Roles: [{ Ref: fn[0].Properties.Role["Fn::GetAtt"][0] }] },
  })).flatMap((policy) => policy.Properties.PolicyDocument.Statement);
  const resources = (service: string) => statements
    .filter((statement) => [statement.Action].flat().some((action: string) => action.startsWith(service + ":")))
    .flatMap((statement) => statement.Resource);
  for (const service of ["dynamodb", "kms"]) {
    expect(resources(service)).not.toHaveLength(0);
    expect(JSON.stringify(resources(service))).not.toContain("*");
  }
  expect(resources("s3").map((resource) => JSON.stringify(resource).match(/\/[^"]+\*/)?.[0]))
    .toEqual(["/media/web/*", "/web/*"]);
  const data = Template.fromJSON(assembly.getStackByName("Data").template);
  data.resourcePropertiesCountIs("AWS::S3::Bucket", {
    CorsConfiguration: { CorsRules: [{ AllowedMethods: ["POST"],
      AllowedOrigins: [Match.anyValue(), ...dev.simMediaOrigins], AllowedHeaders: ["Content-Type"] }] },
  }, 2);
}, 60000);

test("simulator media accepts presigned PUTs from the deployed dashboard and local dev, each origin once", () => {
  const data = Template.fromJSON(createApp().synth().getStackByName("Data").template);
  const buckets = Object.values(data.findResources("AWS::S3::Bucket"))
    .filter(b => JSON.stringify(b.Properties.LifecycleConfiguration ?? {}).includes("ExpireSimMedia"));
  expect(buckets).toHaveLength(1);
  const origins = buckets[0].Properties.CorsConfiguration.CorsRules[0].AllowedOrigins;
  expect(JSON.stringify(origins[0])).toContain("Fn::ImportValue");
  expect(origins.slice(1)).toEqual([...dev.simMediaOrigins]);
  for (const bucket of Object.values(data.findResources("AWS::S3::Bucket"))) {
    for (const rule of bucket.Properties.CorsConfiguration?.CorsRules ?? []) {
      const seen = rule.AllowedOrigins.map((o: unknown) => JSON.stringify(o));
      expect(new Set(seen).size).toBe(seen.length);
    }
  }
}, 60000);
