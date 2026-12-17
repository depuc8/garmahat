import {
  ArnFormat, CfnOutput, Duration, Stack, aws_dynamodb as ddb, aws_iam as iam, aws_lambda as lambda, aws_stepfunctions as sfn,
} from "aws-cdk-lib";
import { Construct } from "constructs";
import { gmFunction } from "./core-function";

/** Dev-stage walkthrough reset (W-1). Invoked by `make walkthrough-reset` with IAM; no trigger. */
export class CoreOps extends Construct {
  readonly reset: lambda.Function;

  constructor(scope: Construct, id: string, table: ddb.ITable, machine: sfn.StateMachine) {
    super(scope, id);
    this.reset = gmFunction(this, "Reset", {
      handler: "garmahat.handlers.ops_reset.handler", memorySize: 512, timeout: Duration.seconds(60),
      environment: { TABLE_NAME: table.tableName, STATE_MACHINE_ARN: machine.stateMachineArn },
    });
    // Scan cannot be limited by LeadingKeys, so this grant is scoped by the table ARN alone.
    this.reset.addToRolePolicy(new iam.PolicyStatement({
      actions: ["GetItem", "Query", "Scan", "PutItem", "UpdateItem", "DeleteItem", "BatchWriteItem", "ConditionCheckItem"]
        .map(action => "dynamodb:" + action),
      resources: [table.tableArn],
    }));
    table.encryptionKey?.grant(this.reset, "kms:Decrypt", "kms:GenerateDataKey");
    this.reset.addToRolePolicy(new iam.PolicyStatement({
      actions: ["states:ListExecutions"], resources: [machine.stateMachineArn],
    }));
    this.reset.addToRolePolicy(new iam.PolicyStatement({
      actions: ["states:StopExecution"],
      resources: [Stack.of(this).formatArn({
        service: "states", resource: "execution", arnFormat: ArnFormat.COLON_RESOURCE_NAME,
        resourceName: `${machine.stateMachineName}:*`,
      })],
    }));
    new CfnOutput(this, "OpsResetFunctionName", { value: this.reset.functionName });
  }
}
