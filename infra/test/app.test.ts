import { Match, Template } from "aws-cdk-lib/assertions";
import { expect, test } from "vitest";
import { createApp } from "../bin/garmahat";

test("rejects other regions before building stacks", () => {
  expect(() => createApp("us-east-1")).toThrow("ap-south-1");
});

test("Lambda defaults and account concurrency guard", () => {
  const assembly = createApp("ap-south-1").synth();
  for (const stack of assembly.stacks) {
    const template = Template.fromJSON(stack.template);
    for (const fn of Object.values(template.findResources("AWS::Lambda::Function"))) {
      expect(fn.Properties).not.toHaveProperty("ReservedConcurrentExecutions");
      expect(fn.Properties).not.toHaveProperty("VpcConfig");
    }
  }
  const core = Template.fromJSON(assembly.getStackByName("Core").template);
  core.hasResourceProperties("AWS::Lambda::Function", {
    Handler: "garmahat.handlers.hello.handler",
    Runtime: "python3.13",
    Architectures: ["x86_64"],
    TracingConfig: { Mode: "Active" },
    LoggingConfig: { LogFormat: "JSON" },
  });
  const weather = core.getResourceId("AWS::Lambda::Function", {
    Properties: {
      Handler: "garmahat.jobs.weather.handler",
      Environment: { Variables: { TABLE_NAME: Match.anyValue() } },
      ReservedConcurrentExecutions: Match.absent(),
      VpcConfig: Match.absent(),
    },
  });
  core.hasResourceProperties("AWS::Events::Rule", {
    ScheduleExpression: "rate(30 minutes)",
    Targets: Match.arrayWith([{ Arn: { "Fn::GetAtt": [weather, "Arn"] }, Id: Match.anyValue() }]),
  });
  core.hasResourceProperties("AWS::Logs::LogGroup", { RetentionInDays: 30 });
}, 60000);
