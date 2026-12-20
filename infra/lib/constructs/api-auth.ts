import {
  CfnOutput, CustomResource, Duration, SecretValue, aws_cognito as cognito, aws_iam as iam,
  aws_secretsmanager as secrets,
} from "aws-cdk-lib";
import { Construct } from "constructs";
import { gmFunction } from "./core-function";

/** Deliberately public demo password for judges (meets the pool policy). */
export const JUDGE_PASSWORD = "WinterHacks-2026-Judge";

export function createStaffPool(scope: Construct): cognito.UserPool {
  const pool = new cognito.UserPool(scope, "StaffPool", {
    selfSignUpEnabled: false,
    signInAliases: { username: true },
    passwordPolicy: {
      minLength: 16, requireDigits: true, requireLowercase: true,
      requireUppercase: true, requireSymbols: true,
    },
  });

  const web = pool.addClient("WebClient", {
    generateSecret: false,
    authFlows: { userSrp: true },
    accessTokenValidity: Duration.hours(12),
    idTokenValidity: Duration.hours(12),
    refreshTokenValidity: Duration.hours(12),
  });
  const smoke = pool.addClient("SmokeClient", {
    authFlows: { adminUserPassword: true },
    enableTokenRevocation: true,
  });

  const groups = ["coordinator", "admin", "test-bot"].map((groupName) =>
    new cognito.CfnUserPoolGroup(scope, `Group-${groupName}`, { groupName, userPoolId: pool.userPoolId }),
  );
  const secret = new secrets.Secret(scope, "TestBotSecret", {
    secretName: "garmahat/dev/test-bot",
    generateSecretString: { passwordLength: 32, requireEachIncludedType: true, excludeCharacters: '"\\ ' },
  });
  const bootstrap = gmFunction(scope, "TestBotBootstrap", {
    handler: "garmahat.handlers.test_bot_bootstrap.handler",
    timeout: Duration.seconds(30),
  });
  secret.grantRead(bootstrap);
  bootstrap.addToRolePolicy(new iam.PolicyStatement({
    actions: ["cognito-idp:AdminCreateUser", "cognito-idp:AdminSetUserPassword", "cognito-idp:AdminAddUserToGroup"],
    resources: [pool.userPoolArn],
  }));
  const user = new CustomResource(scope, "TestBot", {
    serviceToken: bootstrap.functionArn,
    // The demo staff user signs in to the dashboard, so it is a coordinator as well as the smoke-test bot.
    properties: { UserPoolId: pool.userPoolId, SecretArn: secret.secretArn, Groups: ["test-bot", "coordinator"] },
  });
  user.node.addDependency(...groups);

  // Public judge account for the hackathon: the password is shown on the sign-in page on purpose.
  // Coordinator only (no admin, no test-bot). All data on this stage is fake seed data.
  const judgeSecret = new secrets.Secret(scope, "JudgeSecret", {
    secretName: "garmahat/dev/judge",
    secretStringValue: SecretValue.unsafePlainText(JUDGE_PASSWORD),
  });
  judgeSecret.grantRead(bootstrap);
  const judge = new CustomResource(scope, "JudgeUser", {
    serviceToken: bootstrap.functionArn,
    properties: { UserPoolId: pool.userPoolId, SecretArn: judgeSecret.secretArn, Username: "judge", Groups: ["coordinator"] },
  });
  judge.node.addDependency(...groups);

  new CfnOutput(scope, "StaffUserPoolId", { value: pool.userPoolId });
  new CfnOutput(scope, "StaffWebClientId", { value: web.userPoolClientId });
  new CfnOutput(scope, "SmokeClientId", { value: smoke.userPoolClientId });
  return pool;
}
