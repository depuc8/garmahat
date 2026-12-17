import { CrossStackReferences, ReferenceStrength, Stack, StackProps, aws_dynamodb as ddb } from "aws-cdk-lib";
import { Construct } from "constructs";
import { gmFunction } from "../constructs/core-function";
import { CoreWeather } from "../constructs/core-weather";

interface CoreStackProps extends StackProps {
  readonly table: ddb.ITable;
}

export class CoreStack extends Stack {
  constructor(scope: Construct, id: string, props: CoreStackProps) {
    super(scope, id, props);
    CrossStackReferences.of(this).consume(ReferenceStrength.STRONG);
    gmFunction(this, "Hello", { handler: "garmahat.handlers.hello.handler" });
    new CoreWeather(this, "Weather", props.table);
  }
}
