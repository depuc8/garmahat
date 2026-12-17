import { App, Tags, aws_sns as sns } from "aws-cdk-lib";
import { dev } from "../config/dev";
import { ApiStack } from "../lib/stacks/api";
import { ChannelsStack } from "../lib/stacks/channels";
import { CoreStack } from "../lib/stacks/core";
import { DataStack } from "../lib/stacks/data";
import { FoundationStack } from "../lib/stacks/foundation";
import { ObservabilityStack } from "../lib/stacks/observability";
import { WebStack } from "../lib/stacks/web";

export function createApp(region: string = process.env.CDK_DEFAULT_REGION || dev.env.region) {
  if (region !== "ap-south-1" || dev.env.region !== "ap-south-1") {
    throw new Error("Garmahat is restricted to ap-south-1");
  }
  const app = new App();
  Tags.of(app).add("project", "garmahat");
  Tags.of(app).add("stage", dev.stage);
  const props = { env: dev.env };
  const { resources: { dataKey, phoneHashPepper, alarmTopic } } = new FoundationStack(app, "Foundation", props);
  const { resources: data } = new DataStack(app, "Data", { ...props, dataKey });
  const channelProps = { ...props, table: data.coreTable, dataKey, phoneHashPepper, alarmTopic };
  const channels = new ChannelsStack(app, "Channels", channelProps);
  // TODO(T06): Remove the temporary topic when Channels exports its inbound topic.
  const inboundTopic = "inboundTopic" in channels
    ? (channels as ChannelsStack & { inboundTopic: sns.ITopic }).inboundTopic
    : new sns.Topic(channels, "TemporaryInboundTopic");
  new CoreStack(app, "Core", props);
  new ApiStack(app, "Api", {
    ...props, table: data.coreTable, dataKey, simMediaBucket: data.simMediaBucket, inboundTopic,
  });
  new WebStack(app, "Web", props);
  new ObservabilityStack(app, "Observability", props);
  return app;
}

if (require.main === module) createApp().synth();
