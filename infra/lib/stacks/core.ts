import { CrossStackReferences, ReferenceStrength, Stack, StackProps, aws_dynamodb as ddb, aws_sns as sns } from "aws-cdk-lib";
import { Construct } from "constructs";
import { gmFunction } from "../constructs/core-function";
import { CoreWorkflow, VoiceResources } from "../constructs/core-workflow";
import { CoreOps } from "../constructs/core-ops";
import { CoreWeather } from "../constructs/core-weather";
import { CoreRescore } from "../constructs/core-rescore";

interface CoreStackProps extends StackProps {
  readonly alarmTopic: sns.ITopic;
  readonly table: ddb.ITable;
  readonly voice: VoiceResources;
}

export class CoreStack extends Stack {
  readonly workflow: CoreWorkflow;

  constructor(scope: Construct, id: string, props: CoreStackProps) {
    super(scope, id, props);
    CrossStackReferences.of(this).consume(ReferenceStrength.STRONG);
    gmFunction(this, "Hello", { handler: "garmahat.handlers.hello.handler" });
    this.workflow = new CoreWorkflow(this, "Workflow", props.table, props.alarmTopic, props.voice);
    new CoreOps(this, "Ops", props.table, this.workflow.machine);
    new CoreWeather(this, "Weather", props.table);
    new CoreRescore(this, "Rescore", props.table);
  }
}
