import { resolve } from "node:path";
import {
  CfnOutput, CrossStackReferences, Duration, ReferenceStrength, Stack, StackProps, aws_appsync as appsync, aws_dynamodb as ddb,
  aws_iam as iam, aws_kms as kms, aws_lambda as lambda,
  aws_s3 as s3, aws_sns as sns,
} from "aws-cdk-lib";
import { Construct } from "constructs";
import { createStaffPool } from "../constructs/api-auth";
import { ReportApi, ReportApiProps } from "../constructs/api-report";
import { CaseTraceResolver } from "../constructs/api-trace";
import { attachSimulatorResolvers } from "../constructs/api-resolvers";
import { DashboardStatus, attachDashboardResolvers, statusEnvironment } from "../constructs/dash-resolvers";
import { gmFunction } from "../constructs/core-function";
import { createVolunteerAuth } from "../constructs/volunteer-auth";
import { attachVolunteerResolvers } from "../constructs/volunteer-resolvers";

export interface ApiStackProps extends StackProps {
  readonly table: ddb.ITable;
  readonly dataKey: kms.IKey;
  readonly simMediaBucket: s3.IBucket;
  readonly audioOutBucket: s3.IBucket;
  readonly inboundTopic: sns.ITopic;
  readonly report: Omit<ReportApiProps, "table" | "dataKey">;
  readonly dashboard: DashboardStatus;
  /** Volunteer web app URL that one-time links point to; the default is the Amplify main branch. */
  readonly volunteerBaseUrl?: string;
  /** Cities a coordinator without a `custom:cities` claim may act in. Dev has one city. */
  readonly staffDefaultCities?: string;
}

export class ApiStack extends Stack {
  constructor(scope: Construct, id: string, props: ApiStackProps) {
    super(scope, id, props);
    CrossStackReferences.of(this).consume(ReferenceStrength.STRONG);
    new ReportApi(this, "Report", { ...props.report, table: props.table, dataKey: props.dataKey });
    const userPool = createStaffPool(this);
    const volunteers = createVolunteerAuth(this, {
      table: props.table, dataKey: props.dataKey, baseUrl: props.volunteerBaseUrl,
      staffDefaultCities: props.staffDefaultCities,
    });
    const api = new appsync.GraphqlApi(this, "SimulatorApi", {
      name: "garmahat-dev",
      definition: appsync.Definition.fromFile(resolve(__dirname, "../../../contracts/graphql/schema.graphql")),
      authorizationConfig: {
        defaultAuthorization: { authorizationType: appsync.AuthorizationType.USER_POOL, userPoolConfig: { userPool } },
        additionalAuthorizationModes: [
          { authorizationType: appsync.AuthorizationType.IAM },
          // Volunteers: the schema allows them only the operations marked cognito_groups ["volunteer"].
          { authorizationType: appsync.AuthorizationType.USER_POOL, userPoolConfig: { userPool: volunteers.pool } },
        ],
      },
      // AppSync JS has no config of its own: systemStatus and the report lookup read these.
      environmentVariables: { ...statusEnvironment(props.dashboard), TABLE_NAME: props.table.tableName },
      xrayEnabled: true,
      logConfig: { fieldLogLevel: appsync.FieldLogLevel.ERROR, excludeVerboseContent: true },
    });

    const inject = gmFunction(this, "SimInject", {
      handler: "garmahat.handlers.sim_inject.handler",
      environment: { INBOUND_TOPIC_ARN: props.inboundTopic.topicArn, TABLE_NAME: props.table.tableName,
        SIM_MEDIA_BUCKET: props.simMediaBucket.bucketName },
    });
    inject.addToRolePolicy(new iam.PolicyStatement({
      actions: ["s3:DeleteObject"], resources: [props.simMediaBucket.arnForObjects("sim-media/*")],
    }));
    inject.addToRolePolicy(new iam.PolicyStatement({
      actions: ["sns:Publish"], resources: [props.inboundTopic.topicArn],
    }));
    props.dataKey.grant(inject, "kms:GenerateDataKey", "kms:Decrypt");
    inject.addToRolePolicy(new iam.PolicyStatement({
      actions: ["dynamodb:PutItem", "dynamodb:GetItem", "dynamodb:UpdateItem"],
      resources: [props.table.tableArn],
      conditions: { "ForAllValues:StringLike": { "dynamodb:LeadingKeys": ["SIMPHONE#*"] } },
    }));

    const upload = gmFunction(this, "SimUploadUrl", {
      handler: "garmahat.handlers.sim_upload_url.handler",
      environment: { TABLE_NAME: props.table.tableName, SIM_MEDIA_BUCKET: props.simMediaBucket.bucketName,
        AUDIO_OUT_BUCKET: props.audioOutBucket.bucketName },
    });
    upload.addToRolePolicy(new iam.PolicyStatement({
      actions: ["s3:PutObject"], resources: [props.simMediaBucket.arnForObjects("sim-media/*")],
    }));
    upload.addToRolePolicy(new iam.PolicyStatement({
      actions: ["s3:GetObject"],
      resources: [props.simMediaBucket.arnForObjects("sim-media/*"), props.audioOutBucket.arnForObjects("out/*")],
    }));
    upload.addToRolePolicy(new iam.PolicyStatement({
      actions: ["dynamodb:Query"], resources: [props.table.tableArn],
      conditions: { "ForAllValues:StringLike": { "dynamodb:LeadingKeys": ["SIMPHONE#*"] } },
    }));
    props.dataKey.grant(upload, "kms:GenerateDataKey", "kms:Decrypt");

    const tableRole = new iam.Role(this, "SimulatorQueryRole", {
      assumedBy: new iam.ServicePrincipal("appsync.amazonaws.com"),
    });
    // Read actions only, on the core table and the two indexes the dashboard queries (no wildcards).
    tableRole.addToPolicy(new iam.PolicyStatement({
      actions: ["dynamodb:GetItem", "dynamodb:BatchGetItem", "dynamodb:Query", "dynamodb:Scan"],
      resources: [props.table.tableArn, `${props.table.tableArn}/index/GSI1`, `${props.table.tableArn}/index/GSI2`],
    }));
    // The table uses the customer-managed data key, so resolver reads must decrypt.
    props.dataKey.grant(tableRole, "kms:Decrypt");
    // Use the L1 source to avoid the DynamoDB L2's broader read/write grants.
    const tableSource = new appsync.CfnDataSource(this, "SimulatorTable", {
      apiId: api.apiId, name: "SimulatorTable", type: "AMAZON_DYNAMODB",
      serviceRoleArn: tableRole.roleArn,
      dynamoDbConfig: { awsRegion: this.region, tableName: props.table.tableName },
    });
    tableSource.node.addDependency(tableRole);
    const local = api.addNoneDataSource("Local");
    attachSimulatorResolvers(
      this, api, tableSource, local,
      api.addLambdaDataSource("Inject", inject), api.addLambdaDataSource("Upload", upload),
    );

    attachDashboardResolvers(this, api, tableSource, local);
    attachVolunteerResolvers(this, api, {
      table: props.table, dataKey: props.dataKey,
      workflow: props.report.workflow,
      issueLink: api.addLambdaDataSource("IssueLink", volunteers.issueLinkFunction),
    });
    new CaseTraceResolver(this, api, props.table, props.dataKey, props.report.workflow, props.report.mediaBucket);
    const publisher = gmFunction(this, "RealtimePublisher", {
      handler: "garmahat.handlers.rt_publisher.handler",
      environment: { APPSYNC_URL: api.graphqlUrl },
      memorySize: 256,
      timeout: Duration.seconds(10),
    });
    api.grantMutation(publisher, "publishSimMessage", "publishCaseChange", "publishEntityChange");
    props.dataKey.grant(publisher, "kms:Decrypt");
    const streamArn = props.table.tableStreamArn;
    if (!streamArn) throw new Error("The simulator table must have a stream");
    publisher.addToRolePolicy(new iam.PolicyStatement({
      actions: ["dynamodb:DescribeStream", "dynamodb:GetRecords", "dynamodb:GetShardIterator", "dynamodb:ListStreams"],
      resources: [streamArn],
    }));
    publisher.addEventSourceMapping("SimulatorStream", {
      eventSourceArn: streamArn,
      startingPosition: lambda.StartingPosition.TRIM_HORIZON,
      parallelizationFactor: 1,
      batchSize: 10,
      reportBatchItemFailures: true,
      // Simulator messages, case records and volunteer or shelter records. Filters are ORed.
      filters: [
        lambda.FilterCriteria.filter({
          eventName: ["INSERT"], dynamodb: { Keys: { SK: { S: [{ prefix: "MSG#" }] } } },
        }),
        lambda.FilterCriteria.filter({
          eventName: ["INSERT", "MODIFY", "REMOVE"],
          dynamodb: { Keys: { PK: { S: [{ prefix: "CASE#" }] }, SK: { S: ["META"] } } },
        }),
        lambda.FilterCriteria.filter({
          eventName: ["INSERT", "MODIFY"],
          dynamodb: { Keys: { PK: { S: [{ prefix: "VOL#" }, { prefix: "SHELTER#" }] }, SK: { S: ["META"] } } },
        }),
      ],
    });
    new CfnOutput(this, "GraphqlUrl", { value: api.graphqlUrl });
  }
}
