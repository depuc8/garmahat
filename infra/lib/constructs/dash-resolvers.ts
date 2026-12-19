import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { aws_appsync as appsync } from "aws-cdk-lib";
import { Construct } from "constructs";

/** Stage defaults supplied by infra/config/dev.ts. */
export interface DashboardStatus {
  readonly timerScale: number;
  readonly testingMode: boolean;
  readonly whatsappChannel: string;
  readonly modelId: string;
}

export const DASHBOARD_QUERIES = [
  "openCases", "case", "mapSnapshot", "volunteers", "shelters", "cityConfig", "systemStatus",
] as const;

// The pure mapping helpers are shared with the unit tests. AppSync accepts no local imports,
// so each resolver carries a copy with the `export` keywords removed.
export const MAP = readFileSync(resolve(__dirname, "../resolvers/dash-map.js"), "utf8")
  .replace(/^export /gm, "")
  .replace(/env\.parse\(/g, "util.time.parseISO8601ToEpochMilliSeconds(");
export const HEAD = "import { util, runtime } from '@aws-appsync/utils';\n";
// APPSYNC_JS cannot call a function held in a variable, so env.parse( is rewritten to the util call in MAP.
export const ENV = "{ nowMs: util.time.nowEpochMilliSeconds() }";
const READ_ERROR = "if (ctx.error) util.error('Could not read dashboard data', ctx.error.type);";

interface QuerySpec { index?: string; pk: string; pkValue: string; skPrefix?: string; key: string; consistent?: boolean }

const queryFunction = (spec: QuerySpec) => `${HEAD}
export function request(ctx) {
  ${spec.key === "open" ? `if (ctx.args.mode === 'DRILL') { ctx.stash.open = []; return runtime.earlyReturn([]); }` : ""}
  return {
    operation: 'Query',
    ${spec.index ? `index: '${spec.index}',` : ""}
    query: {
      expression: '#pk = :pk${spec.skPrefix ? " AND begins_with(#sk, :sk)" : ""}',
      expressionNames: { '#pk': '${spec.pk}'${spec.skPrefix ? ", '#sk': 'SK'" : ""} },
      expressionValues: util.dynamodb.toMapValues({ ':pk': ${spec.pkValue}${spec.skPrefix ? `, ':sk': '${spec.skPrefix}'` : ""} }),
    },
    ${spec.consistent ? "consistentRead: true," : ""}
  };
}
export function response(ctx) {
  ${READ_ERROR}
  ctx.stash.${spec.key} = ctx.result.items;
  return ctx.result.items;
}
`;

const getFunction = (key: string, pkValue: string, skValue: string, before = "") => `${HEAD}
export function request(ctx) {
  ${before}
  return { operation: 'GetItem', key: util.dynamodb.toMapValues({ PK: ${pkValue}, SK: ${skValue} }), consistentRead: true };
}
export function response(ctx) {
  ${READ_ERROR}
  ctx.stash.${key} = ctx.result;
  return ctx.result;
}
`;

const SCAN_VOLUNTEERS = `${HEAD}
export function request(ctx) {
  // No index lists off-duty volunteers; the roster is small, so one filtered scan is enough.
  const values = { ':volunteer': 'VOL#', ':meta': 'META', ':city': ctx.args.cityId };
  let expression = 'begins_with(#pk, :volunteer) AND #sk = :meta AND cityId = :city';
  if (ctx.args.onDutyOnly) { expression += ' AND onDuty = :on'; values[':on'] = true; }
  return {
    operation: 'Scan',
    filter: { expression, expressionNames: { '#pk': 'PK', '#sk': 'SK' }, expressionValues: util.dynamodb.toMapValues(values) },
  };
}
export function response(ctx) {
  ${READ_ERROR}
  ctx.stash.volunteers = ctx.result.items;
  return ctx.result.items;
}
`;

const REF_FUNCTION = `${HEAD}
export function request(ctx) {
  if (ctx.args.id) { ctx.stash.caseId = ctx.args.id; return runtime.earlyReturn(null); }
  if (!ctx.args.shortRef) util.error('Give id or shortRef', 'BadRequest');
  return { operation: 'GetItem', key: util.dynamodb.toMapValues({ PK: 'REF#' + ctx.args.shortRef.toUpperCase(), SK: 'META' }), consistentRead: true };
}
export function response(ctx) {
  ${READ_ERROR}
  ctx.stash.caseId = ctx.result ? ctx.result.caseId : null;
  return ctx.result;
}
`;

const CASE_FUNCTION = `${HEAD}
export function request(ctx) {
  if (!ctx.stash.caseId) { ctx.stash.items = []; return runtime.earlyReturn([]); }
  return {
    operation: 'Query',
    query: { expression: '#pk = :pk', expressionNames: { '#pk': 'PK' }, expressionValues: util.dynamodb.toMapValues({ ':pk': 'CASE#' + ctx.stash.caseId }) },
    consistentRead: true,
  };
}
export function response(ctx) {
  ${READ_ERROR}
  ctx.stash.items = ctx.result.items;
  return ctx.result.items;
}
`;

const REPORTS_FUNCTION = `${HEAD}
${MAP}
export function request(ctx) {
  const ids = reportIds(ctx.stash.items);
  ctx.stash.reportDocs = [];
  if (ids.length === 0) return runtime.earlyReturn([]);
  const keys = ids.map((id) => util.dynamodb.toMapValues({ PK: 'REPORT#' + id, SK: 'META' }));
  return { operation: 'BatchGetItem', tables: { [ctx.env.TABLE_NAME]: { keys, consistentRead: true } } };
}
export function response(ctx) {
  ${READ_ERROR}
  ctx.stash.reportDocs = ctx.result.data[ctx.env.TABLE_NAME] ?? [];
  return ctx.stash.reportDocs;
}
`;

const pipeline = (body: string) => `${HEAD}
${MAP}
export function request(ctx) { return {}; }
export function response(ctx) {
  const env = ${ENV};
  ${body}
}
`;

const RESPONSES: Record<(typeof DASHBOARD_QUERIES)[number], string> = {
  openCases: "return openCases(ctx.stash.open, ctx.args.mode);",
  case: "return caseDetail(ctx.stash.items, ctx.stash.reportDocs);",
  mapSnapshot: "return mapSnapshot(ctx.stash, ctx.args.mode, env);",
  volunteers: "return volunteerList(ctx.stash.volunteers, env);",
  shelters: "return shelterList(ctx.stash.shelters, env);",
  cityConfig: `
  if (!ctx.stash.meta) util.error('City not found', 'NotFound');
  return cityConfig(ctx.stash.meta, ctx.stash.config);`,
  systemStatus: "return systemStatus(ctx.stash.weather, ctx.stash.config, ctx.env, env);",
};

/** Dashboard reads run as APPSYNC_JS pipelines straight on the core table: no Lambda. */
export function attachDashboardResolvers(
  scope: Construct,
  api: appsync.GraphqlApi,
  table: appsync.CfnDataSource,
  none: appsync.NoneDataSource,
) {
  const runtime = { name: "APPSYNC_JS", runtimeVersion: "1.0.0" };
  const fn = (name: string, code: string) => new appsync.CfnFunctionConfiguration(scope, `Fn${name}`, {
    apiId: api.apiId, name, dataSourceName: table.attrName, runtime, code,
  });
  const open = fn("DashOpenCases", queryFunction({
    index: "GSI1", pk: "GSI1PK", pkValue: "'OPEN#' + ctx.args.cityId", key: "open",
  }));
  const gsi2 = (kind: string, key: string) => queryFunction({
    index: "GSI2", pk: "GSI2PK", pkValue: `'${kind}#' + ctx.args.cityId`, key,
  });
  const onDuty = fn("DashOnDuty", gsi2("ONDUTY", "onDuty"));
  const shelters = fn("DashShelters", gsi2("SHELTER", "shelters"));
  const collectionPoints = fn("DashCollectionPoints", gsi2("CP", "collectionPoints"));
  const hotspots = fn("DashHotspots", gsi2("HOTSPOT", "hotspots"));
  const volunteers = fn("DashVolunteers", SCAN_VOLUNTEERS);
  const weather = fn("DashWeather", queryFunction({
    pk: "PK", pkValue: "'CITY#' + ctx.args.cityId", skPrefix: "WX#", key: "weather",
  }));
  const cityMeta = fn("DashCityMeta", getFunction("meta", "'CITY#' + ctx.args.cityId", "'META'"));
  const cityConfig = fn("DashCityConfig", getFunction(
    "config", "'CITY#' + ctx.args.cityId", "'CONFIG#' + ctx.stash.meta.configVersion",
    "if (!ctx.stash.meta || !ctx.stash.meta.configVersion) return runtime.earlyReturn(null);",
  ));
  const caseFns = [fn("DashCaseRef", REF_FUNCTION), fn("DashCase", CASE_FUNCTION), fn("DashCaseReports", REPORTS_FUNCTION)];

  const stages: Record<(typeof DASHBOARD_QUERIES)[number], appsync.CfnFunctionConfiguration[]> = {
    openCases: [open],
    case: caseFns,
    mapSnapshot: [open, onDuty, shelters, collectionPoints, hotspots],
    volunteers: [volunteers],
    shelters: [shelters],
    cityConfig: [cityMeta, cityConfig],
    systemStatus: [weather, cityMeta, cityConfig],
  };
  for (const fieldName of DASHBOARD_QUERIES) {
    const resolver = new appsync.CfnResolver(scope, `Dash${fieldName}`, {
      apiId: api.apiId, typeName: "Query", fieldName, kind: "PIPELINE",
      runtime, code: pipeline(RESPONSES[fieldName]),
      pipelineConfig: { functions: stages[fieldName].map((f) => f.attrFunctionId) },
    });
    api.addSchemaDependency(resolver);
  }

  // The publish mutations only echo their input to subscribers. Their AWSJSON fields arrive as
  // strings and must go back as objects; a string would be JSON-encoded twice.
  for (const [fieldName, jsonField] of [
    ["publishCaseChange", "summary"], ["publishEntityChange", "data"], ["publishAlert", undefined],
  ] as const) {
    none.createResolver(fieldName, {
      typeName: "Mutation", fieldName, runtime: appsync.FunctionRuntime.JS_1_0_0,
      code: appsync.Code.fromInline(`
export function request(ctx) { return { payload: ctx.args.input }; }
export function response(ctx) {
  const input = { ...ctx.result };
  ${jsonField ? `if (typeof input.${jsonField} === 'string') input.${jsonField} = JSON.parse(input.${jsonField});` : ""}
  return input;
}
`),
    });
  }
}

export function statusEnvironment(status: DashboardStatus): Record<string, string> {
  return {
    TIMER_SCALE: String(status.timerScale),
    TESTING_MODE: String(status.testingMode),
    WHATSAPP_CHANNEL: status.whatsappChannel,
    MODEL_ID: status.modelId,
  };
}

/** Use the existing claim Lambda and then the same consistent reads and mapping as Query.case. */
export function attachAssignCase(scope: Construct, api: appsync.GraphqlApi, offers: appsync.LambdaDataSource) {
  const runtime = { name: "APPSYNC_JS", runtimeVersion: "1.0.0" };
  const claim = new appsync.CfnFunctionConfiguration(scope, "FnDashAssignCase", {
    apiId: api.apiId, name: "DashAssignCase", dataSourceName: offers.name, runtime,
    code: `${HEAD}
export function request(ctx) {
  if (!ctx.identity || !ctx.identity.username) util.unauthorized();
  const groups = ctx.identity.groups ?? [];
  if (!groups.includes('coordinator') && !groups.includes('admin')) util.unauthorized();
  return { operation: 'Invoke', payload: {
    identity: { username: ctx.identity.username, sub: ctx.identity.sub, groups },
    arguments: ctx.args, info: { fieldName: 'assignCase' }, requestId: util.autoId(),
  } };
}
export function response(ctx) {
  if (ctx.error) util.error('Could not assign case', ctx.error.type);
  if (ctx.result.error) util.error(ctx.result.error, 'AssignmentError');
  ctx.stash.caseId = ctx.result.caseId;
  return ctx.result.caseId;
}
`,
  });
  claim.node.addDependency(offers);
  const reads = ["FnDashCase", "FnDashCaseReports"].map(
    (id) => scope.node.findChild(id) as appsync.CfnFunctionConfiguration,
  );
  const resolver = new appsync.CfnResolver(scope, "DashAssignCase", {
    apiId: api.apiId, typeName: "Mutation", fieldName: "assignCase", kind: "PIPELINE",
    runtime, code: pipeline(RESPONSES.case),
    pipelineConfig: { functions: [claim, ...reads].map((f) => f.attrFunctionId) },
  });
  api.addSchemaDependency(resolver);
}
