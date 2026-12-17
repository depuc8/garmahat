import { CfnOutput, Stack, StackProps, aws_amplify as amplify } from "aws-cdk-lib";
import { Construct } from "constructs";

/** Amplify Hosting app with manual (zip) deployments only — no Git connection (erratum E8). */
export class WebStack extends Stack {
  constructor(scope: Construct, id: string, props?: StackProps) {
    super(scope, id, props);
    const app = new amplify.CfnApp(this, "DashboardApp", {
      name: "garmahat-dashboard",
      platform: "WEB",
      // Single-page app: serve index.html for client-side routes such as /sim/phone/<id>.
      customRules: [{
        source: "</^[^.]+$|\\.(?!(css|gif|ico|jpg|jpeg|js|png|txt|svg|woff|woff2|ttf|map|json|webp|mp3|ogg|wav)$)([^.]+$)/>",
        target: "/index.html",
        status: "200",
      }],
    });
    const branch = new amplify.CfnBranch(this, "MainBranch", {
      appId: app.attrAppId, branchName: "main", stage: "PRODUCTION",
    });
    new CfnOutput(this, "AmplifyAppId", { value: app.attrAppId });
    new CfnOutput(this, "DashboardUrl", { value: `https://${branch.branchName}.${app.attrDefaultDomain}` });
  }
}
