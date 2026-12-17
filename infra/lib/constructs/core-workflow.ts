import {
  Duration, aws_dynamodb as ddb, aws_iam as iam, aws_lambda as lambda, aws_sns as sns,
  aws_kms as kms, aws_s3 as s3, aws_stepfunctions as sfn, aws_stepfunctions_tasks as tasks,
} from "aws-cdk-lib";
import { Construct } from "constructs";
import { dev } from "../../config/dev";
import { gmFunction } from "./core-function";

export interface VoiceResources {
  media: s3.IBucket;
  sim: s3.IBucket;
  audioOut: s3.IBucket;
  dataKey: kms.IKey;
  piiKey: kms.IKey;
}

const transcribeRegion = { StringEquals: { "aws:RequestedRegion": "ap-south-1" } };

export class CoreWorkflow extends Construct {
  readonly machine: sfn.StateMachine;
  readonly signal: lambda.Function;
  readonly messenger: lambda.Function;

  constructor(scope: Construct, id: string, table: ddb.ITable, alerts: sns.ITopic, voice: VoiceResources) {
    super(scope, id);
    const environment = { TABLE_NAME: table.tableName };
    const decider = gmFunction(this, "Decider", { handler: "garmahat.services.workflow.decider", environment });
    const arm = gmFunction(this, "Arm", { handler: "garmahat.services.workflow.arm_wait", environment });
    this.signal = gmFunction(this, "Signal", { handler: "garmahat.services.workflow.notify", environment });
    const worker = gmFunction(this, "Worker", {
      handler: "garmahat.handlers.workflow.handler", timeout: Duration.seconds(30),
      environment: { ...environment, ALARM_TOPIC: alerts.topicArn, ROUTING: JSON.stringify(dev.routing) },
    });
    if (dev.routing.matrix === "location") {
      worker.addToRolePolicy(new iam.PolicyStatement({
        actions: ["geo-routes:CalculateRouteMatrix"],
        resources: [`arn:aws:geo-routes:${dev.env.region}::provider/default`],
      }));
    }
    const grant = (fn: lambda.Function, actions: string[], keys: string[]) => {
      fn.addToRolePolicy(new iam.PolicyStatement({
        actions: actions.map(action => "dynamodb:" + action), resources: [table.tableArn],
        conditions: { "ForAllValues:StringLike": { "dynamodb:LeadingKeys": keys } },
      }));
    };
    table.encryptionKey?.grant(decider, "kms:Decrypt");
    for (const fn of [arm, this.signal]) {
      table.encryptionKey?.grant(fn, "kms:Decrypt", "kms:GenerateDataKey");
      // SendTaskSuccess has no IAM resource type. Bind the grant to this function and region.
      new iam.Policy(fn, "CaseCallback", {
        roles: [fn.role!], statements: [new iam.PolicyStatement({
          actions: ["states:SendTaskSuccess"], resources: ["*"],
          conditions: {
            StringEquals: { "aws:RequestedRegion": "ap-south-1" },
            ArnEquals: { "lambda:SourceFunctionArn": fn.functionArn },
          },
        })],
      });
    }
    grant(this.signal, ["GetItem", "UpdateItem"], ["CASE#*"]);
    grant(decider, ["GetItem", "Query"], ["CASE#*"]);
    grant(arm, ["UpdateItem"], ["CASE#*"]);
    grant(worker, ["GetItem", "Query"], ["CITY#*", "REPORT#*"]);
    grant(worker, ["GetItem", "ConditionCheckItem"], ["VOL#*"]);
    grant(worker, ["GetItem", "Query", "PutItem", "UpdateItem"], ["CASE#*", "OUTMSG#*", "SIMPHONE#*", "ALERT#*"]);
    worker.addToRolePolicy(new iam.PolicyStatement({
      actions: ["dynamodb:Query"], resources: [table.tableArn + "/index/GSI2"],
    }));
    alerts.grantPublish(worker);

    const phone: unknown = this.node.tryGetContext("whatsappOriginArn") ?? "";
    if (typeof phone !== "string" || (phone && !/^arn:aws:social-messaging:ap-south-1:[0-9]{12}:phone-number-id\/(phone-number-id-)?[A-Za-z0-9]+$/.test(phone))) {
      throw new Error("whatsappOriginArn must be an ap-south-1 End User Messaging Social phone-number ARN");
    }
    const suffix = phone.split("/")[1];
    const origin = suffix ? "phone-number-id-" + suffix.replace(/^phone-number-id-/, "") : "";
    const media = gmFunction(this, "MediaProcessor", {
      handler: "garmahat.handlers.media_processor.handler", memorySize: 1024, timeout: Duration.seconds(60),
      environment: { ...environment, BED_LLM: JSON.stringify(dev.llm), MEDIA_BUCKET: voice.media.bucketName, SIM_MEDIA_BUCKET: voice.sim.bucketName,
        DATA_KEY_ARN: voice.dataKey.keyArn, WHATSAPP_ORIGIN: origin },
    });
    const messenger = gmFunction(this, "VoiceMessenger", {
      handler: "garmahat.services.messenger.handler",
      environment: { ...environment, WHATSAPP_ORIGIN: origin, NOTICE_PII_KEY_ARN: voice.piiKey.keyArn,
        AUDIO_OUT_BUCKET: voice.audioOut.bucketName, OUTCOME_VOICE_NOTE: String(dev.outcome_voice_note),
        WHATSAPP_META_VERSION: this.node.tryGetContext("whatsappMetaVersion") ?? "v22.0" },
    });
    voice.dataKey.grant(media, "kms:Decrypt", "kms:Encrypt", "kms:DescribeKey", "kms:GenerateDataKey");
    voice.dataKey.grant(messenger, "kms:Decrypt", "kms:GenerateDataKey");
    voice.piiKey.grant(messenger, "kms:Decrypt");
    grant(decider, ["GetItem"], ["REPORT#*"]);
    grant(media, ["GetItem", "UpdateItem"], ["CASE#*", "REPORT#*"]);
    grant(messenger, ["GetItem"], ["REPORT#*", "PARTY#*"]);
    this.messenger = messenger;
    grant(media, ["GetItem", "PutItem", "UpdateItem"], ["SHELTER#*", "SIMPHONE#*", "OUTMSG#*"]);
    this.bindMessenger(media);
    this.bindMessenger(worker);
    grant(messenger, ["GetItem", "PutItem", "UpdateItem"], ["OUTMSG#*"]);
    grant(messenger, ["GetItem", "PutItem"], ["SIMPHONE#*"]);
    messenger.addToRolePolicy(new iam.PolicyStatement({
      actions: ["polly:SynthesizeSpeech"], resources: ["*"],
      conditions: { StringEquals: { "aws:RequestedRegion": "ap-south-1" } },
    }));
    messenger.addToRolePolicy(new iam.PolicyStatement({
      actions: ["s3:GetObject", "s3:PutObject"], resources: [voice.audioOut.arnForObjects("out/*")],
    }));
    messenger.addToRolePolicy(new iam.PolicyStatement({
      actions: ["s3:ListBucket"], resources: [voice.audioOut.bucketArn],
      conditions: { StringLike: { "s3:prefix": "out/*.ogg" } },
    }));
    const audio = voice.media.arnForObjects("media/*/*/audio");
    const transcripts = voice.media.arnForObjects("text/transcribe/*");
    media.addToRolePolicy(new iam.PolicyStatement({
      actions: ["s3:GetObject"], resources: [audio, transcripts, voice.sim.arnForObjects("sim-media/*")],
    }));
    media.addToRolePolicy(new iam.PolicyStatement({ actions: ["s3:PutObject"], resources: [audio, transcripts] }));
    media.addToRolePolicy(new iam.PolicyStatement({
      actions: ["s3:GetBucketLocation"], resources: [voice.media.bucketArn],
    }));
    media.addToRolePolicy(new iam.PolicyStatement({
      actions: ["s3:ListBucket"], resources: [voice.media.bucketArn],
      conditions: { StringLike: { "s3:prefix": ["media/*/*/audio", "text/transcribe/*"] } },
    }));
    media.addToRolePolicy(new iam.PolicyStatement({
      actions: ["transcribe:StartTranscriptionJob"], resources: ["*"], conditions: transcribeRegion,
    }));
    if (phone) {
      media.addToRolePolicy(new iam.PolicyStatement({
        actions: ["social-messaging:GetWhatsAppMessageMedia"], resources: [phone],
      }));
      messenger.addToRolePolicy(new iam.PolicyStatement({
        actions: ["social-messaging:SendWhatsAppMessage", "social-messaging:PostWhatsAppMessageMedia"], resources: [phone],
      }));
    }

    const decide = new tasks.LambdaInvoke(this, "Decide", { lambdaFunction: decider, payloadResponseOnly: true });
    const apply = new tasks.LambdaInvoke(this, "Apply", {
      lambdaFunction: worker, resultPath: sfn.JsonPath.DISCARD,
    });
    const wait = new tasks.LambdaInvoke(this, "ArmWait", {
      lambdaFunction: arm, integrationPattern: sfn.IntegrationPattern.WAIT_FOR_TASK_TOKEN,
      payload: sfn.TaskInput.fromObject({
        caseId: sfn.JsonPath.stringAt("$.caseId"), kind: sfn.JsonPath.stringAt("$.kind"),
        seen: sfn.JsonPath.numberAt("$.seen"), token: sfn.JsonPath.taskToken,
      }),
      taskTimeout: sfn.Timeout.at("$.seconds"), resultPath: sfn.JsonPath.DISCARD,
      retryOnServiceExceptions: false,
    });
    const deadline = new sfn.Wait(this, "Deadline", { time: sfn.WaitTime.timestampPath("$.deadline") });
    wait.addCatch(deadline.next(decide), { errors: ["States.Timeout"], resultPath: sfn.JsonPath.DISCARD });
    // Recompute remaining time on invocation failure instead of retrying the original timeout.
    wait.addCatch(decide, { errors: ["States.TaskFailed"], resultPath: sfn.JsonPath.DISCARD });
    for (const task of [decide, apply]) {
      task.addRetry({ errors: ["States.ALL"], interval: Duration.seconds(2), maxAttempts: 6 });
    }
    const ids = {
      caseId: sfn.JsonPath.stringAt("$.caseId"), reportId: sfn.JsonPath.stringAt("$.reportId"),
      epoch: sfn.JsonPath.numberAt("$.epoch"),
    };
    const start = new tasks.LambdaInvoke(this, "StartTranscription", {
      lambdaFunction: media, payloadResponseOnly: true, resultPath: "$.voice",
      payload: sfn.TaskInput.fromObject({ ...ids, operation: "start" }),
    });
    const collect = (name: string, completed: boolean) => new tasks.LambdaInvoke(this, name, {
      lambdaFunction: media, payloadResponseOnly: true, resultPath: sfn.JsonPath.DISCARD,
      payload: sfn.TaskInput.fromObject({ ...ids, operation: "collect", completed }),
    }).addRetry({ errors: ["States.ALL"], maxAttempts: 3 });
    const notice = new tasks.LambdaInvoke(this, "VoiceCutNotice", {
      lambdaFunction: messenger, payloadResponseOnly: true, resultPath: sfn.JsonPath.DISCARD,
      payload: sfn.TaskInput.fromObject(ids),
    }).addRetry({ errors: ["States.ALL"], maxAttempts: 3 });
    const complete = collect("CollectTranscript", true);
    const unavailable = collect("TranscriptUnavailable", false);
    notice.addCatch(decide, { resultPath: sfn.JsonPath.DISCARD });
    complete.next(notice.next(decide));
    unavailable.next(decide);
    // CustomState avoids the unconditional SDK permission generated by CallAwsService.
    const get = new sfn.CustomState(this, "GetTranscriptionJob", { stateJson: {
      Type: "Task", Resource: "arn:aws:states:::aws-sdk:transcribe:getTranscriptionJob",
      Parameters: { "TranscriptionJobName.$": "$.voice.job" },
      ResultSelector: { "status.$": "$.TranscriptionJob.TranscriptionJobStatus" },
      ResultPath: "$.poll", TimeoutSeconds: 5,
    } });
    const poll = new sfn.Wait(this, "TranscribeWait", { time: sfn.WaitTime.duration(Duration.seconds(2)) });
    poll.next(get);
    get.next(sfn.Choice.jsonata(this, "TranscriptionStatus")
      .when(sfn.Condition.jsonata("{% $states.input.poll.status = 'COMPLETED' %}"), complete)
      .when(sfn.Condition.jsonata("{% $states.input.poll.status = 'FAILED' or $millis() >= $states.input.voice.deadline %}"), unavailable)
      .otherwise(poll));
    for (const task of [start, get]) {
      task.addCatch(unavailable, { resultPath: sfn.JsonPath.DISCARD });
    }
    start.next(new sfn.Choice(this, "Transcribe if voice")
      .when(sfn.Condition.booleanEquals("$.voice.skip", true), decide)
      .otherwise(poll));
    const choice = new sfn.Choice(this, "Action")
      .when(sfn.Condition.stringEquals("$.action", "DONE"), new sfn.Succeed(this, "Done"))
      .when(sfn.Condition.stringEquals("$.action", "WAIT"), wait.next(decide))
      .when(sfn.Condition.stringEquals("$.action", "TRANSCRIBE"), start)
      .otherwise(apply.next(decide));
    this.machine = new sfn.StateMachine(this, "Case", {
      definitionBody: sfn.DefinitionBody.fromChainable(decide.next(choice)),
      stateMachineType: sfn.StateMachineType.STANDARD, tracingEnabled: true,
    });
    this.machine.addToRolePolicy(new iam.PolicyStatement({
      actions: ["transcribe:GetTranscriptionJob"], resources: ["*"], conditions: transcribeRegion,
    }));
  }

  bindMessenger(fn: lambda.Function) {
    fn.addEnvironment("MESSENGER_ARN", this.messenger.functionArn);
    fn.addToRolePolicy(new iam.PolicyStatement({
      actions: ["lambda:InvokeFunction"], resources: [this.messenger.functionArn],
    }));
  }

  bindIntake(fn: lambda.Function) {
    fn.addEnvironment("CASE_WORKFLOW_ARN", this.machine.stateMachineArn);
    this.machine.grantStartExecution(fn);
    this.bindSignal(fn);
  }

  bindSignal(fn: lambda.Function) {
    fn.addEnvironment("CASE_SIGNAL_ARN", this.signal.functionArn);
    fn.addToRolePolicy(new iam.PolicyStatement({
      actions: ["lambda:InvokeFunction"], resources: [this.signal.functionArn],
    }));
  }
}
