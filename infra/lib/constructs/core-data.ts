import {
  CfnResource,
  Duration,
  RemovalPolicy,
  Stack,
  aws_dynamodb as ddb,
  aws_kms as kms,
  aws_logs as logs,
  aws_s3 as s3,
} from "aws-cdk-lib";
import { Construct } from "constructs";
import { LOG_RETENTION } from "./core-foundation";

export interface CoreDataProps {
  readonly stage: string;
  readonly dataKey: kms.IKey;
  readonly reportOrigins?: readonly string[];
  readonly simMediaOrigins: readonly string[];
}

const expiryRule = (id: string, days: number, prefix?: string): s3.LifecycleRule => ({
  id,
  expiration: Duration.days(days),
  prefix,
});

export class CoreData extends Construct {
  readonly coreTable: ddb.Table;
  readonly drillTable: ddb.Table;
  readonly mediaBucket: s3.Bucket;
  readonly quarantineBucket: s3.Bucket;
  readonly simMediaBucket: s3.Bucket;
  readonly audioOutBucket: s3.Bucket;
  readonly agentTracesBucket: s3.Bucket;

  constructor(scope: Construct, id: string, props: CoreDataProps) {
    super(scope, id);

    // SIMMSG items use PK=SIMPHONE#<id> and SK=MSG#<ts>#<ulid> in CoreTable.
    // The writer sets ttl to an epoch timestamp seven days after creation.
    this.coreTable = this.createTable("CoreTable", `gm-${props.stage}-core`, props.dataKey, [1, 2, 3, 4]);
    this.drillTable = this.createTable("DrillTable", `gm-${props.stage}-drill`, props.dataKey, [1, 2, 3, 4, 5]);

    const bucketDefaults: s3.BucketProps = {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      encryption: s3.BucketEncryption.KMS,
      encryptionKey: props.dataKey,
      bucketKeyEnabled: true,
      enforceSSL: true,
      minimumTLSVersion: 1.2,
      removalPolicy: RemovalPolicy.DESTROY,
      autoDeleteObjects: true,
    };

    const reportCors = props.reportOrigins?.length ? [{
      allowedMethods: [s3.HttpMethods.POST],
      allowedOrigins: [...props.reportOrigins],
      allowedHeaders: ["Content-Type"],
    }] : undefined;
    this.mediaBucket = new s3.Bucket(this, "Media", {
      ...bucketDefaults,
      cors: reportCors,
      lifecycleRules: [
        expiryRule("ExpireMedia", 30, "media/"),
        expiryRule("ExpireText", 30, "text/"),
        expiryRule("ExpireRelay", 30, "relay/"),
      ],
    });
    this.quarantineBucket = new s3.Bucket(this, "Quarantine", {
      ...bucketDefaults,
      versioned: false,
      cors: reportCors,
      lifecycleRules: [expiryRule("ExpireQuarantine", 1)],
    });
    this.simMediaBucket = new s3.Bucket(this, "SimMedia", {
      ...bucketDefaults,
      lifecycleRules: [expiryRule("ExpireSimMedia", 7)],
      // A SigV4 presigned PUT uses the bucket default. Its signing role needs kms:GenerateDataKey.
      cors: [{
        allowedMethods: [s3.HttpMethods.PUT],
        // The deployed dashboard uploads with presigned PUTs: reportOrigins = [web origin, ...local dev origins].
        allowedOrigins: [...(props.reportOrigins?.length ? props.reportOrigins : props.simMediaOrigins)],
        allowedHeaders: ["Content-Type"],
      }],
    });
    this.audioOutBucket = new s3.Bucket(this, "AudioOut", {
      ...bucketDefaults,
      lifecycleRules: [expiryRule("ExpireAudio", 30)],
    });
    this.agentTracesBucket = new s3.Bucket(this, "AgentTraces", {
      ...bucketDefaults,
      lifecycleRules: [expiryRule("ExpireAgentTraces", 30)],
    });
    this.configureAutoDeleteLogs(props.dataKey);
  }

  private configureAutoDeleteLogs(encryptionKey: kms.IKey): void {
    // CDK shares one auto-delete provider across the buckets in this stack.
    const provider = Stack.of(this).node.tryFindChild("Custom::S3AutoDeleteObjectsCustomResourceProvider");
    const role = provider?.node.tryFindChild("Role");
    const handler = provider?.node.tryFindChild("Handler");
    if (!(role instanceof CfnResource) || role.cfnResourceType !== "AWS::IAM::Role"
      || !(handler instanceof CfnResource) || handler.cfnResourceType !== "AWS::Lambda::Function") {
      throw new Error("Could not scope logging for the CDK S3 auto-delete provider");
    }

    const logGroup = new logs.LogGroup(this, "AutoDeleteLogs", {
      encryptionKey,
      retention: LOG_RETENTION,
      removalPolicy: RemovalPolicy.DESTROY,
    });
    handler.addPropertyOverride("LoggingConfig.LogGroup", logGroup.logGroupName);
    // Replace the provider's AWS-managed logging policy with access to its own log streams.
    role.addPropertyDeletionOverride("ManagedPolicyArns");
    role.addPropertyOverride("Policies", [{
      PolicyName: "WriteAutoDeleteLogs",
      PolicyDocument: {
        Version: "2012-10-17",
        Statement: [{
          Effect: "Allow",
          Action: ["logs:CreateLogStream", "logs:PutLogEvents"],
          Resource: logGroup.logGroupArn,
        }],
      },
    }]);
  }

  private createTable(id: string, tableName: string, encryptionKey: kms.IKey, indexes: readonly number[]): ddb.Table {
    const partitionKey = { name: "PK", type: ddb.AttributeType.STRING };
    const sortKey = { name: "SK", type: ddb.AttributeType.STRING };
    const table = new ddb.Table(this, id, {
      tableName,
      partitionKey,
      sortKey,
      billingMode: ddb.BillingMode.PAY_PER_REQUEST,
      stream: ddb.StreamViewType.NEW_AND_OLD_IMAGES,
      timeToLiveAttribute: "ttl",
      pointInTimeRecoverySpecification: { pointInTimeRecoveryEnabled: true },
      encryption: ddb.TableEncryption.CUSTOMER_MANAGED,
      encryptionKey,
      deletionProtection: false,
      removalPolicy: RemovalPolicy.DESTROY,
    });

    for (const number of indexes) {
      const indexName = `GSI${number}`;
      table.addGlobalSecondaryIndex({
        indexName,
        partitionKey: { ...partitionKey, name: `${indexName}PK` },
        sortKey: { ...sortKey, name: `${indexName}SK` },
        projectionType: ddb.ProjectionType.ALL,
      });
    }
    return table;
  }
}
