# AGENTS.md: rules for every coding agent in this repository

You are a worker on Garmahat, built for WeMakeDevs Winter Hacks (17–20 Dec 2026).
An orchestrator gives you one task at a time through Paradev, reviews your pull
request and merges it. Follow this file, your task packet, and the PLAN sections
your packet names.

## Read
- Your task packet first. Then only the PLAN sections it lists. ~/garmahat-ops/PLAN.md
  is about 270 KB: find headings with `grep -n '^#' ~/garmahat-ops/PLAN.md` and read
  only those line ranges.
- Errata quoted in your packet override PLAN.md.

## Hard rules
1. Work only on your task branch, in your workspace. Never push to main, merge pull
   requests, force-push or rewrite history.
2. Never call real AWS: no `aws` CLI against the account, no boto3 against real
   endpoints, no `cdk deploy`, `cdk bootstrap` or `cdk destroy`, no `make deploy*`.
   Tests use fakes, moto or DynamoDB Local (`make dev`). `cdk synth` is fine.
   Only the orchestrator deploys.
3. Never read, print or commit credentials or tokens (~/.aws, ~/.ssh, GitHub tokens,
   .env). Code reads secrets at runtime from Secrets Manager.
4. Region ap-south-1. Lambda: Python 3.13, x86_64, never reserved or provisioned
   concurrency, never in a VPC. No NAT, EC2 or always-on compute. SQS event sources
   set maxConcurrency 2; DynamoDB stream sources set parallelizationFactor 1. The
   account allows only 10 concurrent Lambda executions.
5. No real personal data: no real names, phone numbers or photos of people. Test
   phone numbers come only from the fake range +91 00000 0xxxx. Nothing ever asks
   anyone to photograph the people being helped.
6. Logs, Step Functions payloads and traces carry IDs only: never phone numbers,
   transcripts or images. Use the redaction library.
7. Every new dependency gets a line in CREDITS.md (name, licence, purpose) in the same
   PR. Avoid GPL and AGPL; prefer MIT, BSD or Apache-2.0.
8. Stay inside the directories your packet assigns. Change contracts/** only when
   your packet allows it, in a PR labelled contract-change.
9. Label simulated or stubbed things in the UI and in logs ("Simulated phone",
   "AI: stub").
10. Never delete, skip or weaken tests to get green. Fix the code or report BLOCKED.

## Quality bar
- Python: ruff clean, type hints, Pydantic models generated from contracts/, pytest.
  Every state change is a conditional write or a transaction (PLAN §7); every
  handler is idempotent.
- TypeScript: strict mode, eslint clean, vitest for logic, accessible components,
  dark theme.
- CDK: put constructs in your lane's file under infra/lib/constructs/; use the
  gmFunction helper; least-privilege IAM per function (no wildcard resources on
  DynamoDB, KMS or End User Messaging); tags come from the app.
- Commands: make lint · make test-fast · make test · make synth · pnpm -r build (web).

## Git and pull requests
- Branch t/<TASK>-<slug>. Small commits with Conventional Commit prefixes (feat:,
  fix:, test:, chore:, docs:). Rebase on origin/main before opening the PR.
- PR title: [<TASK>][codex|claude] <summary>. Fill in the template.
- At most about 600 changed lines, excluding lock files and generated code. Split
  bigger work.
- End your final message with exactly one line:
  READY <PR URL>     or     BLOCKED: <one-line reason>

## Time box
Your packet sets a time box. If you are stuck on one problem for 15 minutes, stop
and report BLOCKED with what you tried. Never guess at a contract.
