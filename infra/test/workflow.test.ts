import { Match, Template } from "aws-cdk-lib/assertions";
import { expect, test } from "vitest";
import { createApp } from "../bin/garmahat";
import { dev } from "../config/dev";

test("case machine, callback timeout, and per-function workflow permissions", () => {
  const assembly = createApp().synth();
  const core = Template.fromJSON(assembly.getStackByName("Core").template);
  core.resourceCountIs("AWS::StepFunctions::StateMachine", 1);
  const [id, machine] = Object.entries(core.findResources("AWS::StepFunctions::StateMachine"))[0];
  expect(machine.Properties).toMatchObject({
    StateMachineType: "STANDARD", TracingConfiguration: { Enabled: true },
  });
  const parts = machine.Properties.DefinitionString["Fn::Join"][1] as unknown[];
  const definition = JSON.parse(parts.map(p => typeof p === "string" ? p : "ref").join(""));
  expect(definition.StartAt).toBe("Decide");
  expect(definition.States.ArmWait).toMatchObject({
    Resource: expect.stringContaining("lambda:invoke.waitForTaskToken"),
    TimeoutSecondsPath: "$.seconds", Next: "Decide", ResultPath: null,
    Catch: expect.arrayContaining([expect.objectContaining({ ErrorEquals: ["States.Timeout"], Next: "Deadline" })]),
  });
  expect(definition.States.ArmWait.Parameters.Payload).toEqual({
    "caseId.$": "$.caseId", "kind.$": "$.kind", "seen.$": "$.seen", "token.$": "$$.Task.Token",
  });
  expect(definition.States.Deadline).toEqual({ Type: "Wait", TimestampPath: "$.deadline", Next: "Decide" });
  expect(definition.States.Action.Choices).toContainEqual({
    Variable: "$.action", StringEquals: "TRANSCRIBE", Next: "StartTranscription",
  });
  expect(definition.States.TranscribeWait).toEqual({
    Type: "Wait", Seconds: 2, Next: "GetTranscriptionJob",
  });
  expect(definition.States.GetTranscriptionJob).toMatchObject({
    Resource: "arn:aws:states:::aws-sdk:transcribe:getTranscriptionJob",
    Parameters: { "TranscriptionJobName.$": "$.voice.job" },
    ResultSelector: { "status.$": "$.TranscriptionJob.TranscriptionJobStatus" },
    Next: "TranscriptionStatus",
    Catch: [{ ErrorEquals: ["States.ALL"], Next: "TranscriptUnavailable", ResultPath: null }],
  });
  expect(definition.States.TranscriptionStatus).toMatchObject({
    Default: "TranscribeWait",
    Choices: [{ Next: "CollectTranscript" }, { Condition: expect.stringContaining("$millis()"), Next: "TranscriptUnavailable" }],
  });
  expect(definition.States.CollectTranscript.Next).toBe("VoiceCutNotice");
  expect(definition.States.VoiceCutNotice.Next).toBe("Decide");
  const grants = (template: Template, handler: string) => {
    const [fn] = Object.values(template.findResources("AWS::Lambda::Function", { Properties: { Handler: handler } }));
    expect(fn.Properties).not.toHaveProperty("ReservedConcurrentExecutions");
    const role = fn.Properties.Role["Fn::GetAtt"][0];
    return Object.values(template.findResources("AWS::IAM::Policy", { Properties: { Roles: [{ Ref: role }] } }))
      .flatMap(policy => policy.Properties.PolicyDocument.Statement)
      .flatMap(s => [s.Action].flat().map(action => ({ action, resource: s.Resource, condition: s.Condition })));
  };
  const decide = grants(core, "garmahat.services.workflow.decider");
  const arm = grants(core, "garmahat.services.workflow.arm_wait");
  const signal = grants(core, "garmahat.services.workflow.notify");
  for (const list of [decide, arm, signal]) {
    expect(list.filter(g => /^(dynamodb|kms):/.test(g.action)).every(g => g.resource !== "*")).toBe(true);
  }
  expect(decide.filter(g => /^(dynamodb|states):/.test(g.action)).map(g => g.action))
    .toEqual(["dynamodb:GetItem", "dynamodb:Query", "dynamodb:GetItem"]);
  expect(arm.filter(g => g.action.startsWith("dynamodb:")).map(g => g.action)).toEqual(["dynamodb:UpdateItem"]);
  const callbackId = (handler: string) => core.getResourceId("AWS::Lambda::Function", {
    Properties: { Handler: "garmahat.services.workflow." + handler },
  });
  const signalId = callbackId("notify");
  for (const [fn, permissions] of [[callbackId("arm_wait"), arm], [signalId, signal]] as const) {
    expect(permissions.filter(g => g.action.startsWith("states:"))).toEqual([{
      action: "states:SendTaskSuccess", resource: "*",
      condition: {
        StringEquals: { "aws:RequestedRegion": "ap-south-1" },
        ArnEquals: { "lambda:SourceFunctionArn": { "Fn::GetAtt": [fn, "Arn"] } },
      },
    }]);
  }
  const media = grants(core, "garmahat.handlers.media_processor.handler");
  core.hasResourceProperties("AWS::Lambda::Function", {
    Handler: "garmahat.handlers.media_processor.handler", MemorySize: 1024, Timeout: 60,
  });
  expect(media.filter(g => g.action.startsWith("transcribe:"))).toEqual([{
    action: "transcribe:StartTranscriptionJob", resource: "*",
    condition: { StringEquals: { "aws:RequestedRegion": "ap-south-1" } },
  }]);
  expect(JSON.stringify(media.find(g => g.action === "s3:PutObject")?.resource)).toContain("/text/transcribe/*");
  expect(JSON.stringify(media.find(g => g.action === "s3:GetObject")?.resource)).toContain("/sim-media/*");
  const policies = Object.values(core.findResources("AWS::IAM::Policy"))
    .flatMap(policy => policy.Properties.PolicyDocument.Statement);
  expect(policies.filter(s => s.Action === "transcribe:GetTranscriptionJob")).toEqual([{
    Action: "transcribe:GetTranscriptionJob", Effect: "Allow", Resource: "*",
    Condition: { StringEquals: { "aws:RequestedRegion": "ap-south-1" } },
  }]);
  const messenger = grants(core, "garmahat.services.messenger.handler");
  expect(messenger.filter(g => g.action.startsWith("polly:"))).toEqual([{
    action: "polly:SynthesizeSpeech", resource: "*",
    condition: { StringEquals: { "aws:RequestedRegion": "ap-south-1" } },
  }]);
  const audioGrants = messenger.filter(g => g.action.startsWith("s3:"));
  expect(audioGrants.map(g => g.action).sort()).toEqual(["s3:GetObject", "s3:ListBucket", "s3:PutObject"]);
  for (const grant of audioGrants) {
    expect(JSON.stringify(grant.resource)).toContain("AudioOut");
    if (grant.action === "s3:ListBucket") {
      expect(grant.condition).toEqual({ StringLike: { "s3:prefix": "out/*.ogg" } });
    } else {
      expect(JSON.stringify(grant.resource)).toContain("/out/*");
    }
  }
  const worker = grants(core, "garmahat.handlers.workflow.handler");
  expect(worker.filter(g => g.action.startsWith("geo-routes:"))).toEqual([]);
  core.hasResourceProperties("AWS::Lambda::Function", {
    Handler: "garmahat.handlers.workflow.handler",
    Environment: { Variables: { ROUTING: JSON.stringify(dev.routing) } },
  });
  expect(worker.filter(g => g.action.startsWith("states:"))).toEqual([]);
  for (const [stack, handler] of [["Api", "report_api"], ["Channels", "wa_inbound"]]) {
    const template = Template.fromJSON(assembly.getStackByName(stack).template);
    const intake = grants(template, "garmahat.handlers." + handler + ".handler");
    const states = intake.filter(g => g.action.startsWith("states:"));
    expect(states.map(g => g.action)).toEqual(["states:StartExecution"]);
    const [invoke] = intake.filter(g => g.action === "lambda:InvokeFunction");
    expect(invoke.resource["Fn::ImportValue"]).toContain(signalId);
    for (const grant of states) expect(grant.resource["Fn::ImportValue"]).toContain(id);
  }
}, 60000);

test("Location routing grants only the regional default provider", () => {
  const { matrix } = dev.routing;
  try {
    Object.assign(dev.routing, { matrix: "location" });
    const core = Template.fromJSON(createApp().synth().getStackByName("Core").template);
    const grants = Object.values(core.findResources("AWS::IAM::Policy"))
      .flatMap(policy => policy.Properties.PolicyDocument.Statement)
      .filter(s => JSON.stringify(s.Action).includes("geo-routes:"));
    expect(grants).toEqual([{
      Action: "geo-routes:CalculateRouteMatrix", Effect: "Allow",
      Resource: "arn:aws:geo-routes:ap-south-1::provider/default",
    }]);
  } finally {
    Object.assign(dev.routing, { matrix });
  }
}, 60000);

test("ops-reset: no reserved concurrency, least-privilege IAM, name exported", () => {
  const core = Template.fromJSON(createApp().synth().getStackByName("Core").template);
  const [fn] = Object.values(core.findResources("AWS::Lambda::Function", {
    Properties: { Handler: "garmahat.handlers.ops_reset.handler" },
  }));
  expect(fn.Properties).not.toHaveProperty("ReservedConcurrentExecutions");
  expect(fn.Properties).not.toHaveProperty("VpcConfig");
  const role = fn.Properties.Role["Fn::GetAtt"][0];
  const grants = Object.values(core.findResources("AWS::IAM::Policy", { Properties: { Roles: [{ Ref: role }] } }))
    .flatMap(policy => policy.Properties.PolicyDocument.Statement)
    .flatMap(s => [s.Action].flat().map((action: string) => ({ action, resource: JSON.stringify(s.Resource) })));
  for (const g of grants.filter(g => /^(dynamodb|kms|states):/.test(g.action))) {
    expect(g.resource, g.action).not.toBe('"*"');
    expect(g.resource, g.action).not.toContain('"*"');
  }
  expect(grants.filter(g => g.action.startsWith("states:")).map(g => g.action).sort())
    .toEqual(["states:ListExecutions", "states:StopExecution"]);
  expect(grants.some(g => g.action === "lambda:InvokeFunction")).toBe(false);
  expect(Object.keys(core.toJSON().Outputs ?? {}).some(k => k.includes("OpsResetFunctionName"))).toBe(true);
});


test("messenger media posting is limited to the configured WhatsApp origin", () => {
  const phone = "arn:aws:social-messaging:ap-south-1:123456789012:phone-number-id/phone-number-id-test";
  const app = createApp(undefined, { whatsappOriginArn: phone });
  const core = Template.fromJSON(app.synth().getStackByName("Core").template);
  core.hasResourceProperties("AWS::IAM::Policy", {
    PolicyDocument: { Statement: Match.arrayWith([{
      Effect: "Allow",
      Action: ["social-messaging:SendWhatsAppMessage", "social-messaging:PostWhatsAppMessageMedia"],
      Resource: phone,
    }]) },
  });
}, 60000);
