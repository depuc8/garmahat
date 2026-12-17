import {
  Duration, aws_dynamodb as ddb, aws_events as events, aws_events_targets as targets,
  aws_iam as iam,
} from "aws-cdk-lib";
import { Construct } from "constructs";
import { gmFunction } from "./core-function";

export class CoreRescore extends Construct {
  constructor(scope: Construct, id: string, table: ddb.ITable) {
    super(scope, id);
    const job = gmFunction(this, "Job", {
      handler: "garmahat.jobs.rescore.handler",
      environment: { TABLE_NAME: table.tableName },
      memorySize: 256,
      timeout: Duration.seconds(60),
    });
    job.addToRolePolicy(new iam.PolicyStatement({
      actions: ["dynamodb:GetItem", "dynamodb:Query"],
      resources: [table.tableArn],
      conditions: { "ForAllValues:StringLike": { "dynamodb:LeadingKeys": ["CASE#*", "CITY#*"] } },
    }));
    job.addToRolePolicy(new iam.PolicyStatement({
      actions: ["dynamodb:PutItem", "dynamodb:UpdateItem"],
      resources: [table.tableArn],
      conditions: { "ForAllValues:StringLike": { "dynamodb:LeadingKeys": ["CASE#*"] } },
    }));
    job.addToRolePolicy(new iam.PolicyStatement({
      actions: ["dynamodb:Scan"],
      resources: [`${table.tableArn}/index/GSI1`, `${table.tableArn}/index/GSI4`],
    }));
    table.encryptionKey?.grant(job, "kms:Decrypt", "kms:GenerateDataKey");
    // SendTaskSuccess has no IAM resource type. Bind the grant to this function and region.
    new iam.Policy(job, "CaseCallback", {
      roles: [job.role!], statements: [new iam.PolicyStatement({
        actions: ["states:SendTaskSuccess"], resources: ["*"],
        conditions: {
          StringEquals: { "aws:RequestedRegion": "ap-south-1" },
          ArnEquals: { "lambda:SourceFunctionArn": job.functionArn },
        },
      })],
    });
    job.addToRolePolicy(new iam.PolicyStatement({
      actions: ["cloudwatch:PutMetricData"], resources: ["*"],
      conditions: { StringEquals: { "cloudwatch:namespace": "Garmahat" } },
    }));
    new events.Rule(this, "Schedule", {
      schedule: events.Schedule.rate(Duration.minutes(5)),
      targets: [new targets.LambdaFunction(job)],
    });
  }
}
