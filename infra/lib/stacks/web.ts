import { CfnOutput, Stack, StackProps, aws_amplify as amplify, aws_location as location } from "aws-cdk-lib";
import { Construct } from "constructs";

/** Amplify Hosting app with manual (zip) deployments only — no Git connection (erratum E8). */
export class WebStack extends Stack {
  readonly origin: string;
  constructor(scope: Construct, id: string, props?: StackProps) {
    super(scope, id, props);
    const app = new amplify.CfnApp(this, "DashboardApp", {
      name: "garmahat-dashboard",
      platform: "WEB",
      // Single-page app: serve index.html for client-side routes such as /sim/phone/<id>.
      customRules: [{
        // Volunteer app lives under /v/: its own client-side routes fall back to its own index.
        source: "</^\\/v\\/[^.]*$/>",
        target: "/v/index.html",
        status: "200",
      }, {
        // Public report form lives under /r/ (hash routes for its status page).
        source: "</^\\/r\\/[^.]*$/>",
        target: "/r/index.html",
        status: "200",
      }, {
        source: "</^[^.]+$|\\.(?!(css|gif|ico|jpg|jpeg|js|mjs|png|txt|svg|woff|woff2|ttf|map|json|webp|mp3|ogg|wav)$)([^.]+$)/>",
        target: "/index.html",
        status: "200",
      }],
    });
    const branch = new amplify.CfnBranch(this, "MainBranch", {
      appId: app.attrAppId, branchName: "main", stage: "PRODUCTION",
    });
    this.origin = `https://${branch.branchName}.${app.attrDefaultDomain}`;
    // Amazon Location Maps (v2) browser key: tiles and style only, usable only from the dashboard's own pages.
    const mapKey = new location.CfnAPIKey(this, "MapKey", {
      keyName: "garmahat-dashboard-maps",
      description: "Garmahat dashboard base map (Amazon Location Maps, browser key restricted by referrer)",
      noExpiry: true,
      restrictions: {
        allowActions: ["geo-maps:GetTile", "geo-maps:GetStaticMap"],
        allowResources: [`arn:aws:geo-maps:${this.region}::provider/default`],
        allowReferers: [`https://${branch.branchName}.${app.attrDefaultDomain}/*`, "http://localhost:*/*"],
      },
    });
    new CfnOutput(this, "MapKeyName", { value: mapKey.keyName });
    new CfnOutput(this, "AmplifyAppId", { value: app.attrAppId });
    new CfnOutput(this, "DashboardUrl", { value: this.origin });
  }
}
