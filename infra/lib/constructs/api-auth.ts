import {
  CfnOutput, CustomResource, Duration, aws_cognito as cognito, aws_iam as iam,
  aws_secretsmanager as secrets,
} from "aws-cdk-lib";
import { Construct } from "constructs";
import { gmFunction } from "./core-function";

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
    handler: "garmahat.handlers.sim_upload_url.bootstrap_test_bot",
    timeout: Duration.seconds(30),
  });
  secret.grantRead(bootstrap);
  bootstrap.addToRolePolicy(new iam.PolicyStatement({
    actions: ["cognito-idp:AdminCreateUser", "cognito-idp:AdminSetUserPassword", "cognito-idp:AdminAddUserToGroup"],
    resources: [pool.userPoolArn],
  }));
  const user = new CustomResource(scope, "TestBot", {
    serviceToken: bootstrap.functionArn,
    properties: { UserPoolId: pool.userPoolId, SecretArn: secret.secretArn },
  });
  user.node.addDependency(...groups);

  new CfnOutput(scope, "StaffUserPoolId", { value: pool.userPoolId });
  new CfnOutput(scope, "StaffWebClientId", { value: web.userPoolClientId });
  new CfnOutput(scope, "SmokeClientId", { value: smoke.userPoolClientId });
  return pool;
}
