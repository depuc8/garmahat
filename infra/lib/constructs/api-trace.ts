import {
  ArnFormat, Stack, aws_appsync as appsync, aws_dynamodb as ddb, aws_iam as iam,
  aws_kms as kms, aws_logs as logs, aws_s3 as s3,
} from "aws-cdk-lib";
import { Construct } from "constructs";
import { gmFunction } from "./core-function";
import { CoreWorkflow } from "./core-workflow";

export class CaseTraceResolver extends Construct {
  constructor(
    scope: Construct, api: appsync.GraphqlApi, table: ddb.ITable, dataKey: kms.IKey,
    workflow: CoreWorkflow, media: s3.IBucket,
  ) {
    super(scope, "CaseTrace");
    const stack = Stack.of(this);
    const coreLogs = workflow.node.children.filter((child) => child instanceof logs.LogGroup);
    const offerLogs = scope.node.findChild("VolunteerOffersLogs") as logs.LogGroup;
    const fn = gmFunction(this, "Handler", {
      handler: "garmahat.handlers.case_trace.handler",
      environment: {
        TABLE_NAME: table.tableName, CASE_WORKFLOW_ARN: workflow.machine.stateMachineArn,
        MEDIA_BUCKET: media.bucketName,
        CASE_LOG_GROUPS: [...coreLogs, offerLogs].map((group) => group.logGroupName).join(","),
      },
    });
    fn.addToRolePolicy(new iam.PolicyStatement({
      actions: ["dynamodb:GetItem", "dynamodb:Query"], resources: [table.tableArn],
      conditions: { "ForAllValues:StringLike": { "dynamodb:LeadingKeys": ["CASE#*"] } },
    }));
    fn.addToRolePolicy(new iam.PolicyStatement({
      actions: ["kms:Decrypt"], resources: [dataKey.keyArn],
      conditions: { StringEquals: {
        "kms:ViaService": `dynamodb.${stack.region}.${stack.urlSuffix}`,
        "kms:EncryptionContext:aws:dynamodb:tableName": table.tableName,
      } },
    }));
    const transcriptObjects = media.arnForObjects("text/transcribe/*");
    fn.addToRolePolicy(new iam.PolicyStatement({
      actions: ["s3:GetObject"], resources: [transcriptObjects],
    }));
    fn.addToRolePolicy(new iam.PolicyStatement({
      actions: ["kms:Decrypt"], resources: [dataKey.keyArn],
      conditions: {
        StringEquals: { "kms:ViaService": `s3.${stack.region}.${stack.urlSuffix}` },
        StringLike: { "kms:EncryptionContext:aws:s3:arn": [media.bucketArn, transcriptObjects] },
      },
    }));
    fn.addToRolePolicy(new iam.PolicyStatement({
      actions: ["states:DescribeExecution"],
      resources: [stack.formatArn({
        service: "states", resource: "execution",
        resourceName: `${workflow.machine.stateMachineName}:*`, arnFormat: ArnFormat.COLON_RESOURCE_NAME,
      })],
    }));
    api.addLambdaDataSource("CaseTraceSource", fn).createResolver("CaseTrace", {
      typeName: "Case", fieldName: "trace", runtime: appsync.FunctionRuntime.JS_1_0_0,
      code: appsync.Code.fromInline(`
import { util } from '@aws-appsync/utils';
export function request(ctx) {
  const groups = ctx.identity?.groups ?? [];
  if (!groups.includes('coordinator') && !groups.includes('admin')) util.unauthorized();
  return { operation: 'Invoke', payload: { caseId: ctx.source.id } };
}
export function response(ctx) {
  if (ctx.error) util.error('Could not read case trace', ctx.error.type);
  if (ctx.result && ctx.result.triageRecord) {
    return { ...ctx.result, triageRecord: JSON.parse(ctx.result.triageRecord) };
  }
  return ctx.result;
}
`),
    });
  }
}
