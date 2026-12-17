import {
  Duration, aws_dynamodb as ddb, aws_events as events, aws_events_targets as targets,
  aws_iam as iam,
} from "aws-cdk-lib";
import { Construct } from "constructs";
import { gmFunction } from "./core-function";

export class CoreWeather extends Construct {
  constructor(scope: Construct, id: string, table: ddb.ITable) {
    super(scope, id);
    const job = gmFunction(this, "Job", {
      handler: "garmahat.jobs.weather.handler",
      environment: { TABLE_NAME: table.tableName },
      timeout: Duration.seconds(30),
    });
    job.addToRolePolicy(new iam.PolicyStatement({
      actions: ["dynamodb:GetItem", "dynamodb:Query", "dynamodb:PutItem"],
      resources: [table.tableArn],
      conditions: { "ForAllValues:StringEquals": { "dynamodb:LeadingKeys": ["CITY#patna"] } },
    }));
    table.encryptionKey?.grant(job, "kms:Decrypt", "kms:GenerateDataKey");
    new events.Rule(this, "Schedule", {
      schedule: events.Schedule.rate(Duration.minutes(30)),
      targets: [new targets.LambdaFunction(job)],
    });
  }
}
