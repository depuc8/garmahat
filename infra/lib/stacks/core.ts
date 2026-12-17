import { CrossStackReferences, ReferenceStrength, Stack, StackProps, aws_dynamodb as ddb, aws_sns as sns } from "aws-cdk-lib";
import { Construct } from "constructs";
import { gmFunction } from "../constructs/core-function";
import { CoreWorkflow } from "../constructs/core-workflow";
import { CoreWeather } from "../constructs/core-weather";

interface CoreStackProps extends StackProps {
  readonly alarmTopic: sns.ITopic;
  readonly table: ddb.ITable;
}

export class CoreStack extends Stack {
  readonly workflow: CoreWorkflow;

  constructor(scope: Construct, id: string, props: CoreStackProps) {
    super(scope, id, props);
    CrossStackReferences.of(this).consume(ReferenceStrength.STRONG);
    gmFunction(this, "Hello", { handler: "garmahat.handlers.hello.handler" });
    this.workflow = new CoreWorkflow(this, "Workflow", props.table, props.alarmTopic);
    new CoreWeather(this, "Weather", props.table);
  }
}
