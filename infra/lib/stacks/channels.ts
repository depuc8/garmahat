import { CrossStackReferences, ReferenceStrength, Stack, StackProps, aws_sns as sns } from "aws-cdk-lib";
import { Construct } from "constructs";
import { ChannelsInbound, ChannelsInboundProps } from "../constructs/channels-inbound";

export class ChannelsStack extends Stack {
  readonly inboundTopic: sns.Topic;

  constructor(scope: Construct, id: string, props: StackProps & ChannelsInboundProps) {
    super(scope, id, props);
    CrossStackReferences.of(this).consume(ReferenceStrength.STRONG);
    this.inboundTopic = new ChannelsInbound(this, "Channels", props).inboundTopic;
  }
}
