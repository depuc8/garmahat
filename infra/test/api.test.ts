import { Match, Template } from "aws-cdk-lib/assertions";
import { expect, test } from "vitest";
import { createApp } from "../bin/garmahat";

test("simulator API and stream have scoped permissions and expected configuration", () => {
  const template = Template.fromJSON(createApp("ap-south-1").synth().getStackByName("Api").template);
  template.hasResourceProperties("AWS::Cognito::UserPool", {
    AdminCreateUserConfig: { AllowAdminCreateUserOnly: true },
  });
  template.hasResourceProperties("AWS::Cognito::UserPoolClient", {
    GenerateSecret: false,
    ExplicitAuthFlows: Match.arrayWith(["ALLOW_USER_SRP_AUTH"]),
  });
  template.hasResourceProperties("AWS::AppSync::GraphQLApi", {
    AuthenticationType: "AMAZON_COGNITO_USER_POOLS",
    AdditionalAuthenticationProviders: [{ AuthenticationType: "AWS_IAM" }],
    XrayEnabled: true,
    LogConfig: Match.objectLike({ FieldLogLevel: "ERROR", ExcludeVerboseContent: true }),
  });
  template.hasResourceProperties("AWS::Lambda::EventSourceMapping", {
    ParallelizationFactor: 1,
    BatchSize: 10,
    FunctionResponseTypes: ["ReportBatchItemFailures"],
    FilterCriteria: { Filters: [{ Pattern: Match.serializedJson({
      eventName: ["INSERT"], dynamodb: { Keys: { SK: { S: [{ prefix: "MSG#" }] } } },
    }) }] },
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
  for (const fn of Object.values(functions)) {
    expect(fn.Properties).not.toHaveProperty("ReservedConcurrentExecutions");
  }
  for (const policy of Object.values(template.findResources("AWS::IAM::Policy"))) {
    for (const statement of policy.Properties.PolicyDocument.Statement) {
      if ([statement.Action].flat().some((action: string) => action.startsWith("dynamodb:"))) {
        expect(JSON.stringify(statement.Resource)).not.toContain("*");
        expect(statement.Resource).toHaveProperty("Fn::ImportValue");
      }
    }
  }
}, 60000);
