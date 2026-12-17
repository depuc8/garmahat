import { CrossStackReferences, ReferenceStrength, Stack, StackProps } from "aws-cdk-lib";
import { Construct } from "constructs";
import { dev } from "../../config/dev";
import { CoreData, CoreDataProps } from "../constructs/core-data";
import { FoundationStack } from "./foundation";

export interface DataStackProps extends StackProps {
  readonly reportOrigins?: readonly string[];
  readonly dataKey?: CoreDataProps["dataKey"];
}

export class DataStack extends Stack {
  readonly resources: CoreData;

  constructor(scope: Construct, id: string, props: DataStackProps) {
    super(scope, id, props);
    CrossStackReferences.of(this).consume(ReferenceStrength.STRONG);
    this.resources = new CoreData(this, "Resources", {
      stage: dev.stage,
      dataKey: props.dataKey ?? foundationDataKey(scope),
      reportOrigins: props.reportOrigins,
      simMediaOrigins: dev.simMediaOrigins,
    });
  }
}

// The existing app entry point creates Foundation before Data.
function foundationDataKey(scope: Construct): CoreDataProps["dataKey"] {
  const foundation = scope.node.tryFindChild("Foundation");
  if (!(foundation instanceof FoundationStack)) {
    throw new Error("Data requires a dataKey or a sibling FoundationStack named Foundation");
  }
  return foundation.resources.dataKey;
}
