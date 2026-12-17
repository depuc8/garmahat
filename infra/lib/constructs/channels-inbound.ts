import {
  Duration, Stack, aws_cloudwatch as cloudwatch, aws_cloudwatch_actions as actions,
  aws_dynamodb as ddb, aws_iam as iam, aws_kms as kms, aws_lambda_event_sources as sources,
  aws_secretsmanager as secrets, aws_sns as sns, aws_sns_subscriptions as subscriptions, aws_sqs as sqs,
} from "aws-cdk-lib";
import { Construct } from "constructs";
import { dev } from "../../config/dev";
import { CoreWorkflow } from "./core-workflow";
import { gmFunction } from "./core-function";

export interface ChannelsInboundProps {
  readonly workflow: CoreWorkflow;
  readonly table: ddb.ITable;
  readonly dataKey: kms.IKey;
  readonly piiKey: kms.IKey;
  readonly phoneHashPepper: secrets.ISecret;
  readonly alarmTopic: sns.ITopic;
}

export class ChannelsInbound extends Construct {
  readonly inboundTopic: sns.Topic;

  constructor(scope: Construct, id: string, props: ChannelsInboundProps) {
    super(scope, id);
    const stack = Stack.of(this);
    this.inboundTopic = new sns.Topic(this, "InboundTopic", {
      masterKey: props.dataKey, enforceSSL: true,
    });
    this.inboundTopic.addToResourcePolicy(new iam.PolicyStatement({
      principals: [new iam.ServicePrincipal("social-messaging.amazonaws.com")],
      actions: ["sns:Publish"],
      resources: [this.inboundTopic.topicArn],
      conditions: {
        StringEquals: { "aws:SourceAccount": stack.account },
        ArnLike: { "aws:SourceArn": stack.formatArn({ service: "social-messaging", resource: "*" }) },
      },
    }));
    const defaults = { enforceSSL: true, encryption: sqs.QueueEncryption.SQS_MANAGED };
    const dlq = new sqs.Queue(this, "DeadLetters", { ...defaults, retentionPeriod: Duration.days(7) });
    const alarm = dlq.metricApproximateNumberOfMessagesVisible().createAlarm(this, "DeadLetterAlarm", {
      threshold: 1, evaluationPeriods: 1, treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
    });
    alarm.addAlarmAction(new actions.SnsAction(props.alarmTopic));
    const queue = new sqs.Queue(this, "InboundQueue", {
      ...defaults, visibilityTimeout: Duration.seconds(120),
      deadLetterQueue: { queue: dlq, maxReceiveCount: 5 },
    });
    this.inboundTopic.addSubscription(new subscriptions.SqsSubscription(queue, { rawMessageDelivery: false }));
    const fn = gmFunction(this, "WaInbound", {
      handler: "garmahat.handlers.wa_inbound.handler", memorySize: 512, timeout: Duration.seconds(20),
      environment: { TABLE_NAME: props.table.tableName, PEPPER_ARN: props.phoneHashPepper.secretArn,
        BED_LLM: JSON.stringify(dev.llm), NOTICE_PII_KEY_ARN: props.piiKey.keyArn },
    });
    fn.addEventSource(new sources.SqsEventSource(queue, {
      maxConcurrency: 2, batchSize: 5, reportBatchItemFailures: true,
    }));
    props.alarmTopic.grantPublish(fn);
    fn.addEnvironment("ALARM_TOPIC", props.alarmTopic.topicArn);
    props.workflow.bindIntake(fn);
    props.workflow.bindMessenger(fn);
    props.phoneHashPepper.grantRead(fn);
    props.piiKey.grant(fn, "kms:Encrypt");
    fn.addToRolePolicy(new iam.PolicyStatement({
      actions: ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:ConditionCheckItem"],
      resources: [props.table.tableArn],
    }));
    fn.addToRolePolicy(new iam.PolicyStatement({
      actions: ["dynamodb:Query"],
      resources: [props.table.tableArn, ...[1, 2, 3, 4].map((n) => `${props.table.tableArn}/index/GSI${n}`)],
    }));
    fn.addToRolePolicy(new iam.PolicyStatement({
      actions: ["kms:GenerateDataKey", "kms:Decrypt"], resources: [props.dataKey.keyArn],
      conditions: { StringEquals: { "kms:ViaService": `dynamodb.${stack.region}.${stack.urlSuffix}` } },
    }));
  }
}
