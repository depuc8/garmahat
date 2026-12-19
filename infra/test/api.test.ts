import { Match, Template } from "aws-cdk-lib/assertions";
import { expect, test } from "vitest";
import { createApp } from "../bin/garmahat";

test("simulator API and stream have scoped permissions and expected configuration", () => {
  const assembly = createApp("ap-south-1").synth();
  const template = Template.fromJSON(assembly.getStackByName("Api").template);
  template.hasResourceProperties("AWS::Cognito::UserPool", {
    AdminCreateUserConfig: { AllowAdminCreateUserOnly: true },
  });
  template.hasResourceProperties("AWS::Cognito::UserPoolClient", {
    GenerateSecret: false,
    ExplicitAuthFlows: Match.arrayWith(["ALLOW_USER_SRP_AUTH"]),
  });
  template.hasResourceProperties("AWS::AppSync::GraphQLApi", {
    AuthenticationType: "AMAZON_COGNITO_USER_POOLS",
    AdditionalAuthenticationProviders: Match.arrayWith([{ AuthenticationType: "AWS_IAM" }]),
    XrayEnabled: true,
    LogConfig: Match.objectLike({ FieldLogLevel: "ERROR", ExcludeVerboseContent: true }),
  });
  template.hasResourceProperties("AWS::Lambda::EventSourceMapping", {
    ParallelizationFactor: 1,
    BatchSize: 10,
    FunctionResponseTypes: ["ReportBatchItemFailures"],
    FilterCriteria: { Filters: [
      { Pattern: Match.serializedJson({
        eventName: ["INSERT"], dynamodb: { Keys: { SK: { S: [{ prefix: "MSG#" }] } } },
      }) },
      { Pattern: Match.serializedJson({
        eventName: ["INSERT", "MODIFY", "REMOVE"],
        dynamodb: { Keys: { PK: { S: [{ prefix: "CASE#" }] }, SK: { S: ["META"] } } },
      }) },
      { Pattern: Match.serializedJson({
        eventName: ["INSERT", "MODIFY"],
        dynamodb: { Keys: { PK: { S: [{ prefix: "VOL#" }, { prefix: "SHELTER#" }] }, SK: { S: ["META"] } } },
      }) },
    ] },
  });
  const inject = template.getResourceId("AWS::Lambda::Function", {
    Properties: { Handler: "garmahat.handlers.sim_inject.handler" },
  });
  const functions = template.findResources("AWS::Lambda::Function");
  const variables = functions[inject].Properties.Environment.Variables;
  template.hasResourceProperties("AWS::IAM::Policy", {
    Roles: [{ Ref: functions[inject].Properties.Role["Fn::GetAtt"][0] }],
    PolicyDocument: { Statement: Match.arrayWith([{
      Action: "sns:Publish", Effect: "Allow", Resource: variables.INBOUND_TOPIC_ARN,
    }]) },
  });
  template.hasResourceProperties("AWS::AppSync::Resolver", {
    TypeName: "Query", FieldName: "simMediaUrl", Runtime: { Name: "APPSYNC_JS" },
    Code: Match.stringLikeRegexp("util\\.unauthorized"),
  });
  const signer = template.getResourceId("AWS::Lambda::Function", {
    Properties: { Handler: "garmahat.handlers.sim_upload_url.handler" },
  });
  const signerPolicies = template.findResources("AWS::IAM::Policy", {
    Properties: { Roles: [{ Ref: functions[signer].Properties.Role["Fn::GetAtt"][0] }] },
  });
  const signerGrants = Object.values(signerPolicies).flatMap(p => p.Properties.PolicyDocument.Statement);
  const reads = signerGrants.filter(s => [s.Action].flat().includes("s3:GetObject"));
  expect(reads).toHaveLength(1);
  expect(reads[0].Resource).toHaveLength(2);
  expect(JSON.stringify(reads[0].Resource[0])).toContain("/sim-media/*");
  expect(JSON.stringify(reads[0].Resource[1])).toContain("/out/*");
  const publisher = template.getResourceId("AWS::Lambda::Function", {
    Properties: { Handler: "garmahat.handlers.rt_publisher.handler" },
  });
  const data = Template.fromJSON(assembly.getStackByName("Data").template);
  const coreTable = data.getResourceId("AWS::DynamoDB::Table", {
    Properties: { TableName: "gm-dev-core" },
  });
  const dataKeyArn = data.findResources("AWS::DynamoDB::Table")[coreTable]
    .Properties.SSESpecification.KMSMasterKeyId;
  const publisherPolicies = template.findResources("AWS::IAM::Policy", {
    Properties: { Roles: [{ Ref: functions[publisher].Properties.Role["Fn::GetAtt"][0] }] },
  });
  const publisherKmsStatements = Object.values(publisherPolicies)
    .flatMap((policy) => policy.Properties.PolicyDocument.Statement)
    .filter((statement) => [statement.Action].flat().some((action: string) => action.startsWith("kms:")));
  expect(publisherKmsStatements).toEqual([
    { Action: "kms:Decrypt", Effect: "Allow", Resource: dataKeyArn },
  ]);
  template.hasResourceProperties("AWS::AppSync::Resolver", {
    TypeName: "Case", FieldName: "trace", DataSourceName: "CaseTraceSource", Runtime: { Name: "APPSYNC_JS" },
    Code: Match.stringLikeRegexp("util\\.unauthorized"),
  });
  const trace = template.getResourceId("AWS::Lambda::Function", {
    Properties: { Handler: "garmahat.handlers.case_trace.handler" },
  });
  const traceFn = functions[trace].Properties;
  const tracePolicies = template.findResources("AWS::IAM::Policy", {
    Properties: { Roles: [{ Ref: traceFn.Role["Fn::GetAtt"][0] }] },
  });
  const traceStatements = Object.values(tracePolicies).flatMap(p => p.Properties.PolicyDocument.Statement);
  const traceDynamo = traceStatements.filter(s =>
    [s.Action].flat().some((action: string) => action.startsWith("dynamodb:")));
  expect(traceDynamo).toEqual([{
    Action: ["dynamodb:GetItem", "dynamodb:Query"],
    Condition: { "ForAllValues:StringLike": { "dynamodb:LeadingKeys": ["CASE#*"] } },
    Effect: "Allow",
    Resource: expect.objectContaining({ "Fn::ImportValue": expect.any(String) }),
  }]);
  const traceS3 = traceStatements.filter(s =>
    [s.Action].flat().some((action: string) => action.startsWith("s3:")));
  expect(traceS3).toHaveLength(1);
  expect(traceS3[0].Action).toBe("s3:GetObject");
  expect(JSON.stringify(traceS3[0].Resource)).toContain("/text/transcribe/*");
  const logGroups = JSON.stringify(traceFn.Environment.Variables.CASE_LOG_GROUPS);
  expect(logGroups).toContain("WorkerLogs");
  expect(logGroups).toContain("VolunteerOffersLogs");
  for (const fn of Object.values(functions)) {
    expect(fn.Properties).not.toHaveProperty("ReservedConcurrentExecutions");
  }
  for (const policy of Object.values(template.findResources("AWS::IAM::Policy"))) {
    for (const statement of policy.Properties.PolicyDocument.Statement) {
      if ([statement.Action].flat().some((action: string) => action.startsWith("dynamodb:"))) {
        // Every resource is the table or one named index of it.
        for (const resource of [statement.Resource].flat()) {
          expect(JSON.stringify(resource)).not.toContain("*");
          expect(JSON.stringify(resource)).toContain("Fn::ImportValue");
        }
      }
    }
  }
}, 60000);
