import {
  CfnOutput, Stack, aws_apigateway as api, aws_dynamodb as ddb, aws_iam as iam,
  aws_kms as kms, aws_s3 as s3, aws_secretsmanager as secrets,
} from "aws-cdk-lib";
import { Construct } from "constructs";
import { CoreWorkflow } from "./core-workflow";
import { gmFunction } from "./core-function";

export interface ReportApiProps {
  readonly workflow: CoreWorkflow;
  table: ddb.ITable;
  dataKey: kms.IKey;
  phoneHashPepper: secrets.ISecret;
  mediaBucket: s3.IBucket;
  quarantineBucket: s3.IBucket;
  origins: readonly string[];
  whatsappNumber: string;
}

const string = (maxLength: number): api.JsonSchema => ({ type: api.JsonSchemaType.STRING, minLength: 1, maxLength });
const number = api.JsonSchemaType.NUMBER;
const object = (required: string[], properties: Record<string, api.JsonSchema>): api.JsonSchema => ({
  schema: api.JsonSchemaVersion.DRAFT4, type: api.JsonSchemaType.OBJECT, required, properties, additionalProperties: false,
});

export class ReportApi extends Construct {
  constructor(scope: Construct, id: string, props: ReportApiProps) {
    super(scope, id);
    const stack = Stack.of(this);
    const fn = gmFunction(this, "Handler", {
      handler: "garmahat.handlers.report_api.handler",
      environment: {
        TABLE_NAME: props.table.tableName, PEPPER_ARN: props.phoneHashPepper.secretArn,
        AUDIO_BUCKET: props.mediaBucket.bucketName, QUARANTINE_BUCKET: props.quarantineBucket.bucketName,
        REPORT_ORIGINS: props.origins.join(","), REPORT_WHATSAPP_NUMBER: props.whatsappNumber,
      },
    });
    props.workflow.bindIntake(fn);
    props.phoneHashPepper.grantRead(fn);
    fn.addToRolePolicy(new iam.PolicyStatement({
      actions: ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"],
      resources: [props.table.tableArn],
      conditions: { "ForAllValues:StringLike": { "dynamodb:LeadingKeys": [
        "CASE#*", "REF#GM-*", "COUNTER#caseRef", "REPORT#*", "PARTY#*",
        "CASE_EVENT#*", "WEBSTATUS#*", "WEBRATE#*",
      ] } },
    }));
    fn.addToRolePolicy(new iam.PolicyStatement({
      actions: ["s3:PutObject"],
      resources: [props.mediaBucket.arnForObjects("media/web/*"), props.quarantineBucket.arnForObjects("web/*")],
    }));
    fn.addToRolePolicy(new iam.PolicyStatement({
      actions: ["kms:GenerateDataKey", "kms:Decrypt"], resources: [props.dataKey.keyArn],
      conditions: { StringEquals: { "kms:ViaService": ["s3", "dynamodb"].map(
        (service) => `${service}.${stack.region}.${stack.urlSuffix}`,
      ) } },
    }));
    const rest = new api.RestApi(this, "Rest", {
      endpointTypes: [api.EndpointType.REGIONAL],
      cloudWatchRole: false,
      deployOptions: {
        stageName: "dev", throttlingRateLimit: 10, throttlingBurstLimit: 20,
        dataTraceEnabled: false, loggingLevel: api.MethodLoggingLevel.OFF,
      },
    });
    const integration = new api.LambdaIntegration(fn);
    const validator = rest.addRequestValidator("Validate", { validateRequestBody: true, validateRequestParameters: true });

    const add = (resource: api.Resource, method: string, schema?: api.JsonSchema) => {
      const token: Record<string, boolean> = resource.path.includes("{statusToken}") ? { "method.request.path.statusToken": true } : {};
      resource.addMethod(method, integration, {
        requestValidator: validator,
        requestParameters: {
          ...token,
          ...(schema && { "method.request.header.Content-Type": true }),
        },
        requestModels: schema && {
          "$default": rest.addModel(`${resource.node.id}Body`, { contentType: "application/json", schema }),
        },
      });
      resource.addMethod("OPTIONS", integration, {
        requestValidator: validator,
        requestParameters: {
          ...token, "method.request.header.Origin": true, "method.request.header.Access-Control-Request-Method": true,
        },
      });
    };
    const v1 = rest.root.addResource("v1");
    const reports = v1.addResource("reports");
    const status = reports.addResource("{statusToken}");
    add(v1.addResource("uploads"), "POST", object(["kind", "contentType", "sizeBytes"], {
      kind: { type: api.JsonSchemaType.STRING, enum: ["audio", "image"] },
      contentType: string(64), sizeBytes: { type: api.JsonSchemaType.INTEGER, minimum: 1, maximum: 5 * 1024 * 1024 },
    }));
    add(reports, "POST", object(["location", "clientRequestId"], {
      location: object(["lat", "lng", "accuracyM", "source"], {
        lat: { type: number, minimum: 25.52, maximum: 25.68 },
        lng: { type: number, minimum: 85.03, maximum: 85.25 },
        accuracyM: { type: number, minimum: 0 },
        source: { type: api.JsonSchemaType.STRING, enum: ["map_pin", "browser"] },
      }),
      clientRequestId: string(300), text: { ...string(4000), minLength: 0 }, phone: string(16),
      language: string(32), audioKey: string(80), imageKey: string(80),
    }));
    add(status, "GET");
    add(status.addResource("answers"), "POST", object(["question", "answer"], {
      question: string(300), answer: string(4000),
    }));
    add(status.addResource("cancel"), "POST");
    for (const [id, type] of [["ClientError", api.ResponseType.DEFAULT_4XX], ["ServerError", api.ResponseType.DEFAULT_5XX]] as const) {
      rest.addGatewayResponse(id, {
        type, responseHeaders: { "Access-Control-Allow-Origin": `'${props.origins[0]}'`, "Cache-Control": "'no-store'" },
      });
    }
    new CfnOutput(stack, "ReportApiUrl", { value: rest.url });
  }
}
