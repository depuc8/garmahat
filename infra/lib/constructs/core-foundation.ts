import {
  ArnFormat,
  RemovalPolicy,
  Stack,
  aws_iam as iam,
  aws_kms as kms,
  aws_logs as logs,
  aws_secretsmanager as secretsmanager,
  aws_sns as sns,
} from "aws-cdk-lib";
import { Construct } from "constructs";

export const LOG_RETENTION = logs.RetentionDays.ONE_MONTH;

export class CoreFoundation extends Construct {
  readonly dataKey: kms.Key;
  readonly piiKey: kms.Key;
  readonly phoneHashPepper: secretsmanager.Secret;
  readonly alarmTopic: sns.Topic;
  readonly logGroupDefaults: Pick<logs.LogGroupProps, "encryptionKey" | "retention">;

  constructor(scope: Construct, id: string, stage: string) {
    super(scope, id);
    const stack = Stack.of(this);
    const keyDefaults = { enableKeyRotation: true, removalPolicy: RemovalPolicy.DESTROY };
    this.dataKey = new kms.Key(this, "DataKey", { ...keyDefaults, alias: "alias/gm-data" });
    this.piiKey = new kms.Key(this, "PiiKey", { ...keyDefaults, alias: "alias/gm-pii" });

    this.dataKey.addToResourcePolicy(new iam.PolicyStatement({
      principals: [new iam.ServicePrincipal(`logs.${stack.region}.${stack.urlSuffix}`)],
      actions: ["kms:Encrypt", "kms:Decrypt", "kms:ReEncrypt*", "kms:GenerateDataKey*", "kms:DescribeKey"],
      // In a KMS key policy, "*" refers to the key that carries the policy.
      resources: ["*"],
      conditions: {
        ArnLike: {
          "kms:EncryptionContext:aws:logs:arn": stack.formatArn({
            service: "logs", resource: "log-group", resourceName: "*", arnFormat: ArnFormat.COLON_RESOURCE_NAME,
          }),
        },
      },
    }));
    this.logGroupDefaults = { encryptionKey: this.dataKey, retention: LOG_RETENTION };

    this.phoneHashPepper = new secretsmanager.Secret(this, "PhoneHashPepper", {
      secretName: `garmahat/${stage}/phone-hash-pepper`,
      generateSecretString: { passwordLength: 64 },
      removalPolicy: RemovalPolicy.DESTROY,
    });

    this.alarmTopic = new sns.Topic(this, "AlarmTopic", {
      topicName: `gm-${stage}-alarms`,
      masterKey: this.dataKey,
      enforceSSL: true,
    });
    const alarmPublisher = new iam.ServicePrincipal("cloudwatch.amazonaws.com");
    const alarmSource = {
      StringEquals: { "aws:SourceAccount": stack.account },
      ArnLike: {
        "aws:SourceArn": stack.formatArn({
          service: "cloudwatch", resource: "alarm", resourceName: "*", arnFormat: ArnFormat.COLON_RESOURCE_NAME,
        }),
      },
    };
    this.alarmTopic.addToResourcePolicy(new iam.PolicyStatement({
      principals: [alarmPublisher],
      actions: ["sns:Publish"],
      resources: [this.alarmTopic.topicArn],
      conditions: alarmSource,
    }));
    this.dataKey.addToResourcePolicy(new iam.PolicyStatement({
      principals: [alarmPublisher],
      actions: ["kms:GenerateDataKey*", "kms:Decrypt"],
      resources: ["*"],
      conditions: alarmSource,
    }));
    this.dataKey.addToResourcePolicy(new iam.PolicyStatement({
      principals: [new iam.ServicePrincipal("social-messaging.amazonaws.com")],
      actions: ["kms:GenerateDataKey*", "kms:Decrypt"],
      resources: ["*"],
      conditions: {
        StringEquals: { "aws:SourceAccount": stack.account },
        ArnLike: {
          "aws:SourceArn": stack.formatArn({ service: "social-messaging", resource: "*" }),
        },
      },
    }));
  }
}
