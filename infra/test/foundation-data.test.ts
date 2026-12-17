import { App } from "aws-cdk-lib";
import { Match, Template } from "aws-cdk-lib/assertions";
import { expect, test } from "vitest";
import { dev } from "../config/dev";
import { FoundationStack } from "../lib/stacks/foundation";
import { DataStack } from "../lib/stacks/data";

const app = new App();
const foundation = new FoundationStack(app, "Foundation", { env: dev.env });
const data = new DataStack(app, "Data", { env: dev.env, dataKey: foundation.resources.dataKey });
const foundationTemplate = Template.fromStack(foundation);
const dataTemplate = Template.fromStack(data);

test("Foundation creates rotating keys, a generated pepper, and an encrypted alarm topic", () => {
  foundationTemplate.resourcePropertiesCountIs("AWS::KMS::Key", { EnableKeyRotation: true }, 2);
  foundationTemplate.hasResourceProperties("AWS::KMS::Alias", { AliasName: "alias/gm-data" });
  foundationTemplate.hasResourceProperties("AWS::KMS::Alias", { AliasName: "alias/gm-pii" });
  foundationTemplate.hasResourceProperties("AWS::SecretsManager::Secret", {
    Name: "garmahat/dev/phone-hash-pepper",
    GenerateSecretString: { PasswordLength: 64 },
    SecretString: Match.absent(),
  });
  foundationTemplate.hasResourceProperties("AWS::SNS::Topic", {
    TopicName: "gm-dev-alarms",
    KmsMasterKeyId: Match.anyValue(),
  });
  expect(foundation.resources.logGroupDefaults.retention).toBe(30);
  expect(foundation.resources.logGroupDefaults.encryptionKey).toBe(foundation.resources.dataKey);
});

test("Core and drill tables share the base schema, with GSI5 exclusive to drill", () => {
  dataTemplate.resourceCountIs("AWS::DynamoDB::Table", 2);
  for (const [suffix, indexes] of [["core", [1, 2, 3, 4]], ["drill", [1, 2, 3, 4, 5]]] as const) {
    const keySchema = (prefix: string) => [
      { AttributeName: `${prefix}PK`, KeyType: "HASH" },
      { AttributeName: `${prefix}SK`, KeyType: "RANGE" },
    ];
    dataTemplate.hasResource("AWS::DynamoDB::Table", {
      DeletionPolicy: "Delete",
      UpdateReplacePolicy: "Delete",
      Properties: {
        TableName: `gm-dev-${suffix}`,
        KeySchema: Match.exact(keySchema("")),
        AttributeDefinitions: Match.exact(["", ...indexes.map((n) => `GSI${n}`)].flatMap((prefix) => [
          { AttributeName: `${prefix}PK`, AttributeType: "S" },
          { AttributeName: `${prefix}SK`, AttributeType: "S" },
        ])),
        GlobalSecondaryIndexes: Match.exact(indexes.map((number) => ({
          IndexName: `GSI${number}`,
          KeySchema: keySchema(`GSI${number}`),
          Projection: { ProjectionType: "ALL" },
        }))),
        BillingMode: "PAY_PER_REQUEST",
        StreamSpecification: { StreamViewType: "NEW_AND_OLD_IMAGES" },
        TimeToLiveSpecification: { AttributeName: "ttl", Enabled: true },
        PointInTimeRecoverySpecification: { PointInTimeRecoveryEnabled: true },
        SSESpecification: { SSEEnabled: true, SSEType: "KMS", KMSMasterKeyId: Match.anyValue() },
        DeletionProtectionEnabled: false,
      },
    });
  }
});

test("Every bucket is private, encrypted, requires TLS, and auto-deletes its contents", () => {
  const buckets = dataTemplate.findResources("AWS::S3::Bucket");
  expect(Object.keys(buckets)).toHaveLength(5);
  dataTemplate.resourcePropertiesCountIs("AWS::S3::Bucket", {
    PublicAccessBlockConfiguration: {
      BlockPublicAcls: true,
      BlockPublicPolicy: true,
      IgnorePublicAcls: true,
      RestrictPublicBuckets: true,
    },
    BucketEncryption: {
      ServerSideEncryptionConfiguration: [{
        BucketKeyEnabled: true,
        ServerSideEncryptionByDefault: { SSEAlgorithm: "aws:kms", KMSMasterKeyID: Match.anyValue() },
      }],
    },
  }, 5);

  for (const [id, bucket] of Object.entries(buckets)) {
    expect(bucket.DeletionPolicy).toBe("Delete");
    expect(bucket.UpdateReplacePolicy).toBe("Delete");
    dataTemplate.hasResourceProperties("Custom::S3AutoDeleteObjects", { BucketName: { Ref: id } });
    const resources = [{ "Fn::GetAtt": [id, "Arn"] }, { "Fn::Join": ["", [{ "Fn::GetAtt": [id, "Arn"] }, "/*"]] }];
    dataTemplate.hasResourceProperties("AWS::S3::BucketPolicy", {
      Bucket: { Ref: id },
      PolicyDocument: {
        Statement: Match.arrayWith([
          Match.objectLike({ Effect: "Deny", Condition: { Bool: { "aws:SecureTransport": "false" } }, Resource: resources }),
          Match.objectLike({ Effect: "Deny", Condition: { NumericLessThan: { "s3:TlsVersion": 1.2 } }, Resource: resources }),
          Match.objectLike({ Effect: "Allow", Resource: resources }),
        ]),
      },
    });
  }
});

test("Lifecycle rules and simulator PUT CORS match the stage configuration", () => {
  const lifecycle = (...rules: { Id: string; ExpirationInDays: number; Prefix?: string }[]) => ({
    Rules: rules.map((rule) => ({ ...rule, Status: "Enabled" })),
  });
  dataTemplate.hasResourceProperties("AWS::S3::Bucket", {
    LifecycleConfiguration: lifecycle(
      { Id: "ExpireMedia", ExpirationInDays: 30, Prefix: "media/" },
      { Id: "ExpireText", ExpirationInDays: 30, Prefix: "text/" },
      { Id: "ExpireRelay", ExpirationInDays: 30, Prefix: "relay/" },
    ),
  });
  dataTemplate.hasResourceProperties("AWS::S3::Bucket", {
    LifecycleConfiguration: lifecycle({ Id: "ExpireQuarantine", ExpirationInDays: 1 }),
    VersioningConfiguration: Match.absent(),
  });
  dataTemplate.hasResourceProperties("AWS::S3::Bucket", {
    LifecycleConfiguration: lifecycle({ Id: "ExpireSimMedia", ExpirationInDays: 7 }),
    CorsConfiguration: { CorsRules: [{
      AllowedOrigins: [...dev.simMediaOrigins],
      AllowedMethods: ["PUT"],
      AllowedHeaders: ["Content-Type"],
    }] },
  });
  for (const id of ["ExpireAudio", "ExpireAgentTraces"]) {
    dataTemplate.hasResourceProperties("AWS::S3::Bucket", {
      LifecycleConfiguration: lifecycle({ Id: id, ExpirationInDays: 30 }),
    });
  }
});

test("The auto-delete provider has scoped IAM access and no reserved concurrency", () => {
  foundationTemplate.resourceCountIs("AWS::IAM::Role", 0);
  foundationTemplate.resourceCountIs("AWS::IAM::Policy", 0);
  foundationTemplate.resourceCountIs("AWS::IAM::ManagedPolicy", 0);
  dataTemplate.resourceCountIs("AWS::IAM::Role", 1);
  dataTemplate.resourceCountIs("AWS::IAM::Policy", 0);
  dataTemplate.resourceCountIs("AWS::IAM::ManagedPolicy", 0);
  const logGroups = dataTemplate.findResources("AWS::Logs::LogGroup", {
    Properties: { RetentionInDays: 30, KmsKeyId: Match.anyValue() },
  });
  const [logGroupId] = Object.keys(logGroups);
  expect(Object.keys(logGroups)).toHaveLength(1);
  dataTemplate.hasResourceProperties("AWS::IAM::Role", {
    ManagedPolicyArns: Match.absent(),
    Policies: Match.exact([{
      PolicyName: "WriteAutoDeleteLogs",
      PolicyDocument: {
        Version: "2012-10-17",
        Statement: [{
          Effect: "Allow",
          Action: ["logs:CreateLogStream", "logs:PutLogEvents"],
          Resource: { "Fn::GetAtt": [logGroupId, "Arn"] },
        }],
      },
    }]),
  });
  dataTemplate.resourceCountIs("AWS::Lambda::Function", 1);
  dataTemplate.hasResourceProperties("AWS::Lambda::Function", {
    ReservedConcurrentExecutions: Match.absent(),
    LoggingConfig: { LogGroup: { Ref: logGroupId } },
  });
});
