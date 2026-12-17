import { Stack, StackProps } from "aws-cdk-lib";
import { Construct } from "constructs";
import { dev } from "../../config/dev";
import { CoreFoundation } from "../constructs/core-foundation";

export class FoundationStack extends Stack {
  readonly resources: CoreFoundation;

  constructor(scope: Construct, id: string, props: StackProps) {
    super(scope, id, props);
    this.resources = new CoreFoundation(this, "Resources", dev.stage);
  }
}
