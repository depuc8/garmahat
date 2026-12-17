import { Stack, StackProps } from "aws-cdk-lib";
import { Construct } from "constructs";
import { gmFunction } from "../constructs/core-function";

export class CoreStack extends Stack {
  constructor(scope: Construct, id: string, props: StackProps) {
    super(scope, id, props);
    gmFunction(this, "Hello", { handler: "garmahat.handlers.hello.handler" });
  }
}
