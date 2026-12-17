import {
  Duration, aws_dynamodb as ddb, aws_iam as iam, aws_lambda as lambda, aws_sns as sns,
  aws_stepfunctions as sfn, aws_stepfunctions_tasks as tasks,
} from "aws-cdk-lib";
import { Construct } from "constructs";
import { gmFunction } from "./core-function";

export class CoreWorkflow extends Construct {
  readonly machine: sfn.StateMachine;

  constructor(scope: Construct, id: string, table: ddb.ITable, alerts: sns.ITopic) {
    super(scope, id);
    const environment = { TABLE_NAME: table.tableName };
    const decider = gmFunction(this, "Decider", { handler: "garmahat.services.workflow.decider", environment });
    const arm = gmFunction(this, "Arm", { handler: "garmahat.services.workflow.arm_wait", environment });
    const worker = gmFunction(this, "Worker", {
      handler: "garmahat.handlers.workflow.handler", timeout: Duration.seconds(30),
      environment: { ...environment, ALARM_TOPIC: alerts.topicArn },
    });
    const grant = (fn: lambda.Function, actions: string[], keys: string[]) => {
      fn.addToRolePolicy(new iam.PolicyStatement({
        actions: actions.map(action => "dynamodb:" + action), resources: [table.tableArn],
        conditions: { "ForAllValues:StringLike": { "dynamodb:LeadingKeys": keys } },
      }));
    };
    table.encryptionKey?.grant(decider, "kms:Decrypt");
    table.encryptionKey?.grant(arm, "kms:Decrypt", "kms:GenerateDataKey");
    grant(decider, ["GetItem", "Query"], ["CASE#*"]);
    grant(arm, ["UpdateItem"], ["CASE#*"]);
    grant(worker, ["GetItem", "Query"], ["CITY#*", "REPORT#*"]);
    grant(worker, ["GetItem", "ConditionCheckItem"], ["VOL#*"]);
    grant(worker, ["GetItem", "Query", "PutItem", "UpdateItem"], ["CASE#*", "OUTMSG#*", "SIMPHONE#*", "ALERT#*"]);
    worker.addToRolePolicy(new iam.PolicyStatement({
      actions: ["dynamodb:Query"], resources: [table.tableArn + "/index/GSI2"],
    }));
    alerts.grantPublish(worker);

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
    const choice = new sfn.Choice(this, "Action")
      .when(sfn.Condition.stringEquals("$.action", "DONE"), new sfn.Succeed(this, "Done"))
      .when(sfn.Condition.stringEquals("$.action", "WAIT"), wait.next(decide))
      .otherwise(apply.next(decide));
    this.machine = new sfn.StateMachine(this, "Case", {
      definitionBody: sfn.DefinitionBody.fromChainable(decide.next(choice)),
      stateMachineType: sfn.StateMachineType.STANDARD, tracingEnabled: true,
    });
    this.grantCallback(arm);
  }

  private grantCallback(fn: lambda.Function) {
    // Separate policy avoids a dependency cycle through the machine's invoke grant.
    new iam.Policy(fn, "CaseCallback", {
      roles: [fn.role!], statements: [new iam.PolicyStatement({
        actions: ["states:SendTaskSuccess"], resources: [this.machine.stateMachineArn],
      })],
    });
  }

  bindIntake(fn: lambda.Function) {
    fn.addEnvironment("CASE_WORKFLOW_ARN", this.machine.stateMachineArn);
    this.machine.grantStartExecution(fn);
    this.grantCallback(fn);
  }
}
