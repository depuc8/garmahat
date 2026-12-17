import { Match, Template } from "aws-cdk-lib/assertions";
import { expect, test } from "vitest";
import { createApp } from "../bin/garmahat";
import { dev } from "../config/dev";

test("encrypted EUM ingress, bounded queue consumer and scoped grants", () => {
  const stack = createApp("ap-south-1").synth().getStackByName("Channels");
  const template = Template.fromJSON(stack.template);
  template.hasResourceProperties("AWS::SNS::Topic", { KmsMasterKeyId: Match.anyValue() });
  template.hasResourceProperties("AWS::SNS::TopicPolicy", {
    PolicyDocument: { Statement: Match.arrayWith([Match.objectLike({
      Effect: "Allow", Action: "sns:Publish", Principal: { Service: "social-messaging.amazonaws.com" },
      Condition: {
        StringEquals: { "aws:SourceAccount": dev.env.account },
        ArnLike: { "aws:SourceArn": { "Fn::Join": ["", [
          "arn:", { Ref: "AWS::Partition" }, `:social-messaging:ap-south-1:${dev.env.account}:*`,
        ]] } },
      },
    })]) },
  });
  template.hasResourceProperties("AWS::SNS::Subscription", { Protocol: "sqs", RawMessageDelivery: false });
  template.resourceCountIs("AWS::SQS::Queue", 2);
  template.hasResourceProperties("AWS::SQS::Queue", { RedrivePolicy: { maxReceiveCount: 5 } });
  template.hasResourceProperties("AWS::Lambda::Function", {
    Handler: "garmahat.handlers.wa_inbound.handler", ReservedConcurrentExecutions: Match.absent(),
  });
  template.hasResourceProperties("AWS::Lambda::EventSourceMapping", {
    BatchSize: 5, ScalingConfig: { MaximumConcurrency: 2 }, FunctionResponseTypes: ["ReportBatchItemFailures"],
  });
  const services = new Set<string>();
  for (const policy of Object.values(template.findResources("AWS::IAM::Policy"))) {
    for (const statement of policy.Properties.PolicyDocument.Statement) {
      for (const action of [statement.Action].flat()) {
        const service = action.split(":")[0];
        if (["kms", "dynamodb"].includes(service)) {
          services.add(service);
          expect(JSON.stringify(statement.Resource)).not.toContain("*");
        }
      }
    }
  }
  expect(services).toEqual(new Set(["kms", "dynamodb"]));
}, 60000);
