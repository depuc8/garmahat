import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { aws_appsync as appsync, aws_dynamodb as ddb, aws_iam as iam, aws_kms as kms } from "aws-cdk-lib";
import { Construct } from "constructs";
import { gmFunction } from "./core-function";
import { CoreWorkflow } from "./core-workflow";
import { ENV, HEAD, MAP, attachAssignCase } from "./dash-resolvers";

// Pure helpers shared with the unit tests; AppSync accepts no imports, so they are inlined.
const VOL_MAP = readFileSync(resolve(__dirname, "../resolvers/vol-map.js"), "utf8").replace(/^export /gm, "");
const CODE_HEAD = `${HEAD}${MAP}\n${VOL_MAP}\n`;

// The caller's identity is the Cognito username, which is the volunteer ID. No argument names a volunteer.
const OWN_KEY = `
  if (!ctx.identity || !ctx.identity.username) util.unauthorized();
  const volunteerId = ctx.identity.username;
  const key = util.dynamodb.toMapValues({ PK: 'VOL#' + volunteerId, SK: 'META' });`;

const ME = `${CODE_HEAD}
export function request(ctx) {${OWN_KEY}
  return { operation: 'GetItem', key, consistentRead: true };
}
export function response(ctx) {
  if (ctx.error) util.error('Could not read your record', ctx.error.type);
  if (!ctx.result) util.error('Volunteer not found', 'NotFound');
  const env = ${ENV};
  return selfView(volunteerOf(ctx.result, env));
}
`;

// An empty expressionValues map is rejected, so it is left out when the condition has no values.
const CONDITION_OF = `
function conditionOf(c) {
  const out = { expression: c.expression, expressionNames: c.expressionNames };
  if (c.expressionValues) out.expressionValues = util.dynamodb.toMapValues(c.expressionValues);
  return out;
}
`;

const SET_DUTY_READ = `${CODE_HEAD}
export function request(ctx) {${OWN_KEY}
  if (ctx.args.position && !validPoint(ctx.args.position)) util.error('Invalid position', 'BadRequest');
  if (ctx.args.bag && bagMap(ctx.args.bag) === null) util.error('Invalid bag', 'BadRequest');
  return { operation: 'GetItem', key, consistentRead: true };
}
export function response(ctx) {
  if (ctx.error) util.error('Could not read your record', ctx.error.type);
  if (!ctx.result) util.error('Volunteer not found', 'NotFound');
  ctx.stash.vol = ctx.result;
  return ctx.result;
}
`;

const SET_DUTY_WRITE = `${CODE_HEAD}${CONDITION_OF}
export function request(ctx) {${OWN_KEY}
  const plan = dutyUpdate(ctx.args, ctx.stash.vol, volunteerId, util.time.nowISO8601());
  return {
    operation: 'UpdateItem',
    key,
    update: { expression: plan.expression, expressionNames: plan.names, expressionValues: util.dynamodb.toMapValues(plan.values) },
    condition: conditionOf(plan.condition),
  };
}
export function response(ctx) {
  if (ctx.error && ctx.error.type === 'DynamoDB:ConditionalCheckFailedException') util.error('Your volunteer account is not active', 'Forbidden');
  if (ctx.error) util.error('Could not update duty', ctx.error.type);
  const env = ${ENV};
  return selfView(volunteerOf(ctx.result, env));
}
`;

const PIPELINE = `export function request(ctx) { return {}; }
export function response(ctx) { return ctx.prevResult; }
`;

const UPDATE_POSITION = `${CODE_HEAD}${CONDITION_OF}
export function request(ctx) {${OWN_KEY}
  if (!validPoint(ctx.args.position)) util.error('Invalid position', 'BadRequest');
  if (typeof ctx.args.accuracyM === 'number' && ctx.args.accuracyM < 0) util.error('Invalid accuracy', 'BadRequest');
  const plan = positionUpdate(ctx.args, util.time.nowISO8601());
  return {
    operation: 'UpdateItem',
    key,
    update: { expression: plan.expression, expressionNames: plan.names, expressionValues: util.dynamodb.toMapValues(plan.values) },
    condition: conditionOf(plan.condition),
  };
}
export function response(ctx) {
  if (ctx.error && ctx.error.type === 'DynamoDB:ConditionalCheckFailedException') util.error('Your volunteer account is not active', 'Forbidden');
  if (ctx.error) util.error('Could not update position', ctx.error.type);
  return true;
}
`;

export interface VolunteerResolverProps {
  readonly table: ddb.ITable;
  readonly dataKey: kms.IKey;
  readonly workflow: CoreWorkflow;
  readonly issueLink: appsync.LambdaDataSource;
}

/** me, setDuty and updatePosition run as APPSYNC_JS on the core table, scoped to the caller's own VOL# item. */
export function attachVolunteerResolvers(scope: Construct, api: appsync.GraphqlApi, props: VolunteerResolverProps) {
  const role = new iam.Role(scope, "VolunteerTableRole", { assumedBy: new iam.ServicePrincipal("appsync.amazonaws.com") });
  role.addToPolicy(new iam.PolicyStatement({
    actions: ["dynamodb:GetItem", "dynamodb:UpdateItem"],
    resources: [props.table.tableArn],
    conditions: { "ForAllValues:StringLike": { "dynamodb:LeadingKeys": ["VOL#*"] } },
  }));
  props.dataKey.grant(role, "kms:Decrypt", "kms:GenerateDataKey");
  const source = new appsync.CfnDataSource(scope, "VolunteerTable", {
    apiId: api.apiId, name: "VolunteerTable", type: "AMAZON_DYNAMODB", serviceRoleArn: role.roleArn,
    dynamoDbConfig: { awsRegion: props.table.stack.region, tableName: props.table.tableName },
  });
  source.node.addDependency(role);

  const runtime = { name: "APPSYNC_JS", runtimeVersion: "1.0.0" };
  const resolvers: appsync.CfnResolver[] = [];
  const unit = (typeName: string, fieldName: string, code: string) => resolvers.push(new appsync.CfnResolver(
    scope, `Vol${fieldName}`, { apiId: api.apiId, typeName, fieldName, dataSourceName: source.attrName, runtime, code },
  ));
  unit("Query", "me", ME);
  unit("Mutation", "updatePosition", UPDATE_POSITION);

  const fn = (name: string, code: string) => new appsync.CfnFunctionConfiguration(scope, `Fn${name}`, {
    apiId: api.apiId, name, dataSourceName: source.attrName, runtime, code,
  });
  resolvers.push(new appsync.CfnResolver(scope, "VolsetDuty", {
    apiId: api.apiId, typeName: "Mutation", fieldName: "setDuty", kind: "PIPELINE", runtime, code: PIPELINE,
    pipelineConfig: { functions: [fn("VolSetDutyRead", SET_DUTY_READ), fn("VolSetDutyWrite", SET_DUTY_WRITE)].map((f) => f.attrFunctionId) },
  }));
  for (const resolver of resolvers) api.addSchemaDependency(resolver);

  // The AppSync direct Lambda resolver passes the resolver context, including identity and arguments.
  props.issueLink.createResolver("issueVolunteerLink", { typeName: "Mutation", fieldName: "issueVolunteerLink" });

  const fnOffers = gmFunction(scope, "VolunteerOffers", {
    handler: "garmahat.handlers.volunteer.handler",
    environment: { TABLE_NAME: props.table.tableName },
  });
  props.workflow.bindMessenger(fnOffers);
  props.dataKey.grant(fnOffers, "kms:Decrypt", "kms:GenerateDataKey");
  props.workflow.bindSignal(fnOffers);
  fnOffers.addToRolePolicy(new iam.PolicyStatement({
    actions: ["dynamodb:GetItem", "dynamodb:UpdateItem", "dynamodb:PutItem", "dynamodb:Query"],
    resources: [props.table.tableArn],
    conditions: { "ForAllValues:StringLike": { "dynamodb:LeadingKeys": ["VOL#*", "CASE#*", "SIMPHONE#*", "OUTMSG#*"] } },
  }));
  fnOffers.addToRolePolicy(new iam.PolicyStatement({
    actions: ["dynamodb:GetItem"], resources: [props.table.tableArn],
    conditions: { "ForAllValues:StringLike": { "dynamodb:LeadingKeys": ["CITY#*", "SHELTER#*"] } },
  }));
  fnOffers.addToRolePolicy(new iam.PolicyStatement({
    actions: ["dynamodb:Query"], resources: [props.table.tableArn + "/index/GSI2"],
    conditions: { "ForAllValues:StringLike": { "dynamodb:LeadingKeys": ["SHELTER#*"] } },
  }));
  fnOffers.addToRolePolicy(new iam.PolicyStatement({
    actions: ["dynamodb:Query"], resources: [props.table.tableArn + "/index/GSI4"],
  }));
  fnOffers.addToRolePolicy(new iam.PolicyStatement({
    actions: ["dynamodb:PutItem"], resources: [props.table.tableArn],
    conditions: { "ForAllValues:StringLike": { "dynamodb:LeadingKeys": ["HOLDER#VOL#*", "SHELTER#*"] } },
  }));
  const offers = api.addLambdaDataSource("VolunteerOffersSource", fnOffers);
  attachAssignCase(scope, api, offers);
  for (const fieldName of ["respondToOffer", "markReached", "recordOutcome"]) {
    offers.createResolver(fieldName, { typeName: "Mutation", fieldName });
  }
  offers.createResolver("promptBeds", {
    typeName: "Mutation", fieldName: "promptBeds",
    requestMappingTemplate: appsync.MappingTemplate.fromString(`{
      "version":"2018-05-29", "operation":"Invoke",
      "payload":{"identity":$util.toJson($ctx.identity),"arguments":$util.toJson($ctx.args),
        "info":{"fieldName":"promptBeds"},"requestId":"$util.autoId()"}
    }`),
    responseMappingTemplate: appsync.MappingTemplate.fromString(
      "#if($ctx.error)$util.error($ctx.error.message, $ctx.error.type)#end\n$util.toJson($ctx.result)"),
  });
  for (const fieldName of ["pendingOffers", "activeCase"]) {
    offers.createResolver(fieldName, { typeName: "VolunteerSelf", fieldName });
  }
}
