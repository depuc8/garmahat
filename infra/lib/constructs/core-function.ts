import { execFileSync } from "node:child_process";
import { cpSync } from "node:fs";
import { join, resolve } from "node:path";
import { DockerImage, aws_lambda as lambda, aws_logs as logs, Duration } from "aws-cdk-lib";
import { Construct } from "constructs";
import { dev } from "../../config/dev";

const backend = resolve(__dirname, "../../../backend");

function bundle(output: string): true {
  const input = execFileSync("uv", ["export", "--color=never", "--locked", "--no-dev", "--no-emit-project"], {
    cwd: backend,
  });
  execFileSync("uv", [
    "pip", "install", "--python-version", "3.13", "--python-platform", "x86_64-manylinux2014",
    "--only-binary=:all:", "--link-mode=copy", "--require-hashes", "--target", output, "-r", "-",
  ], { cwd: backend, input });
  cpSync(join(backend, "garmahat"), join(output, "garmahat"), {
    recursive: true,
    filter: (path) => !path.endsWith("__pycache__"),
  });
  return true;
}

type GmFunctionProps = Pick<lambda.FunctionProps, "handler" | "environment" | "memorySize" | "timeout">;

export function gmFunction(scope: Construct, id: string, props: GmFunctionProps): lambda.Function {
  return new lambda.Function(scope, id, {
    handler: props.handler,
    environment: props.environment,
    // Lambda defaults (3 s, 128 MB) are too tight for a cold start plus KMS and SNS calls.
    memorySize: props.memorySize ?? 512,
    timeout: props.timeout ?? Duration.seconds(15),
    runtime: lambda.Runtime.PYTHON_3_13,
    architecture: { x86_64: lambda.Architecture.X86_64 }[dev.lambda.architecture],
    tracing: lambda.Tracing.ACTIVE,
    loggingFormat: lambda.LoggingFormat.JSON,
    logGroup: new logs.LogGroup(scope, `${id}Logs`, { retention: logs.RetentionDays.ONE_MONTH }),
    code: lambda.Code.fromAsset(backend, {
      exclude: [".venv", ".pytest_cache", ".ruff_cache", "tests", "**/__pycache__"],
      bundling: {
        // CDK requires an image. Local bundling always succeeds or throws before fallback.
        image: DockerImage.fromRegistry("unused"),
        local: { tryBundle: bundle },
      },
    }),
  });
}
