import { CfnOutput, Duration, aws_cognito as cognito, aws_dynamodb as ddb, aws_iam as iam, aws_kms as kms } from "aws-cdk-lib";
import { Construct } from "constructs";
import { gmFunction } from "./core-function";

export const DEFAULT_VOLUNTEER_BASE_URL = "https://main.d2lai7t6jdi97c.amplifyapp.com/v/";

export interface VolunteerAuthProps {
  readonly table: ddb.ITable;
  readonly dataKey: kms.IKey;
  /** Where the volunteer web app lives; the link is this URL plus `#u=<volunteerId>&t=<token>`. */
  readonly baseUrl?: string;
  /** Cities a coordinator may act in when their token has no `custom:cities` claim (dev has one city). */
  readonly staffDefaultCities?: string;
}

export interface VolunteerAuth {
  readonly pool: cognito.UserPool;
  readonly issueLinkFunction: ReturnType<typeof gmFunction>;
}

/** Volunteers sign in only with a one-time link token through CUSTOM_AUTH; there are no passwords. */
export function createVolunteerAuth(scope: Construct, props: VolunteerAuthProps): VolunteerAuth {
  const triggers = gmFunction(scope, "AuthTriggers", {
    handler: "garmahat.handlers.auth_triggers.handler",
    environment: { TABLE_NAME: props.table.tableName },
    memorySize: 256,
    timeout: Duration.seconds(5),
  });
  // Verify reads the token item and deletes it (single use); it never writes or lists.
  triggers.addToRolePolicy(new iam.PolicyStatement({
    actions: ["dynamodb:GetItem", "dynamodb:DeleteItem"],
    resources: [props.table.tableArn],
    conditions: { "ForAllValues:StringLike": { "dynamodb:LeadingKeys": ["AUTH#*"] } },
  }));
  props.dataKey.grant(triggers, "kms:Decrypt");

  const pool = new cognito.UserPool(scope, "VolunteerPool", {
    selfSignUpEnabled: false,
    signInAliases: { username: true },
    accountRecovery: cognito.AccountRecovery.NONE,
    mfa: cognito.Mfa.OFF,
    lambdaTriggers: {
      defineAuthChallenge: triggers,
      createAuthChallenge: triggers,
      verifyAuthChallengeResponse: triggers,
    },
  });
  const web = pool.addClient("VolunteerWebClient", {
    generateSecret: false,
    // CUSTOM_AUTH only: no SRP, no password flows. CDK adds refresh-token auth by itself.
    authFlows: { custom: true },
    preventUserExistenceErrors: true,
    enableTokenRevocation: true,
    accessTokenValidity: Duration.hours(1),
    idTokenValidity: Duration.hours(1),
    refreshTokenValidity: Duration.hours(14),
  });
  new cognito.CfnUserPoolGroup(scope, "Group-volunteer", { groupName: "volunteer", userPoolId: pool.userPoolId });

  const issue = gmFunction(scope, "IssueVolunteerLink", {
    handler: "garmahat.handlers.issue_volunteer_link.handler",
    environment: {
      TABLE_NAME: props.table.tableName,
      VOLUNTEER_POOL_ID: pool.userPoolId,
      VOLUNTEER_BASE_URL: props.baseUrl ?? DEFAULT_VOLUNTEER_BASE_URL,
      STAFF_DEFAULT_CITIES: props.staffDefaultCities ?? "",
    },
    memorySize: 256,
    timeout: Duration.seconds(10),
  });
  issue.addToRolePolicy(new iam.PolicyStatement({
    actions: ["dynamodb:GetItem"], resources: [props.table.tableArn],
    conditions: { "ForAllValues:StringLike": { "dynamodb:LeadingKeys": ["VOL#*"] } },
  }));
  // The link and its audit item go in one transaction.
  issue.addToRolePolicy(new iam.PolicyStatement({
    actions: ["dynamodb:PutItem"], resources: [props.table.tableArn],
    conditions: { "ForAllValues:StringLike": { "dynamodb:LeadingKeys": ["AUTH#*", "AUDIT#*"] } },
  }));
  props.dataKey.grant(issue, "kms:Decrypt", "kms:GenerateDataKey");
  issue.addToRolePolicy(new iam.PolicyStatement({
    actions: ["cognito-idp:AdminCreateUser", "cognito-idp:AdminSetUserPassword", "cognito-idp:AdminAddUserToGroup"],
    resources: [pool.userPoolArn],
  }));

  new CfnOutput(scope, "VolunteerUserPoolId", { value: pool.userPoolId });
  new CfnOutput(scope, "VolunteerWebClientId", { value: web.userPoolClientId });
  return { pool, issueLinkFunction: issue };
}
