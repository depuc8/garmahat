import { aws_appsync as appsync } from "aws-cdk-lib";
import { Construct } from "constructs";

const query = (thread: boolean) => `
import { util } from '@aws-appsync/utils';

export function request(ctx) {
  const pk = ${thread ? "'SIMPHONE#' + ctx.args.phoneId" : "'SIMPHONES'"};
  ${thread ? `const limit = ctx.args.limit ?? 50;
  if (limit < 1) util.error('limit must be positive', 'BadRequest');` : ""}
  return {
    operation: 'Query',
    query: {
      expression: '#pk = :pk AND begins_with(#sk, :prefix)',
      expressionNames: { '#pk': 'PK', '#sk': 'SK' },
      expressionValues: util.dynamodb.toMapValues({ ':pk': pk, ':prefix': '${thread ? "MSG#" : "PHONE#"}' }),
    },
    ${thread ? "limit, scanIndexForward: false, consistentRead: true," : ""}
  };
}

export function response(ctx) {
  if (ctx.error) util.error('Could not read simulator data', ctx.error.type);
  const items = ctx.result.items;
  ${thread ? `return items.reverse().map((item) => {
    const [, at, id] = item.SK.split('#');
    return {
      ...item,
      phoneId: ctx.args.phoneId,
      id: item.id ?? id,
      at: item.at ?? at,
      // AWSJSON fields must be returned as objects; a string would be JSON-encoded twice.
      payload: typeof item.payload === 'string' ? JSON.parse(item.payload) : item.payload,
    };
  });` : "return items.map((item) => ({ ...item, id: item.SK.slice(6) }));"}
}
`;

export function attachSimulatorResolvers(
  scope: Construct,
  api: appsync.GraphqlApi,
  table: appsync.CfnDataSource,
  none: appsync.NoneDataSource,
  inject: appsync.LambdaDataSource,
  upload: appsync.LambdaDataSource,
) {
  const runtime = appsync.FunctionRuntime.JS_1_0_0;
  for (const [fieldName, thread] of [["simPhones", false], ["simThread", true]] as const) {
    const resolver = new appsync.CfnResolver(scope, fieldName, {
      apiId: api.apiId, dataSourceName: table.attrName, typeName: "Query", fieldName,
      runtime: { name: "APPSYNC_JS", runtimeVersion: "1.0.0" }, code: query(thread),
    });
    api.addSchemaDependency(resolver);
  }

  for (const [fieldName, source] of [["simSend", inject], ["simUploadUrl", upload]] as const) {
    // The AppSync direct Lambda resolver passes the resolver context, including arguments.
    source.createResolver(fieldName, { typeName: "Mutation", fieldName });
  }

  upload.createResolver("simMediaUrl", {
    typeName: "Query", fieldName: "simMediaUrl", runtime,
    code: appsync.Code.fromInline(`
import { util } from '@aws-appsync/utils';

export function request(ctx) {
  return { operation: 'Invoke', payload: { operation: 'read', arguments: ctx.args } };
}
export function response(ctx) {
  if (ctx.error) util.error('Could not sign simulator media', ctx.error.type);
  if (!ctx.result) util.unauthorized();
  return ctx.result;
}
`),
  });

  none.createResolver("publishSimMessage", {
    typeName: "Mutation", fieldName: "publishSimMessage", runtime,
    code: appsync.Code.fromInline(`
export function request(ctx) { return { payload: ctx.args.input }; }
export function response(ctx) {
  const message = ctx.result;
  return {
    ...message,
    payload: typeof message.payload === 'string' ? JSON.parse(message.payload) : message.payload,
  };
}
`),
  });
  // The schema's @aws_subscribe applies AppSync's built-in phoneId argument filter.
}
