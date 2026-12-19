<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-dark.svg">
    <img src="docs/assets/logo-light.svg" alt="Garmahat" width="420">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/depuc8/garmahat/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/depuc8/garmahat/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-0C9A4E">
  <img alt="AWS ap-south-1" src="https://img.shields.io/badge/AWS-ap--south--1-EC5A13">
  <img alt="Python 3.13" src="https://img.shields.io/badge/python-3.13-6A37EE">
  <img alt="React + TypeScript" src="https://img.shields.io/badge/React-TypeScript-6A37EE">
  <img alt="AI triage: stub" src="https://img.shields.io/badge/AI%20triage-stub-494948">
  <img alt="WeMakeDevs Winter Hacks 2026" src="https://img.shields.io/badge/WeMakeDevs-Winter%20Hacks%202026-14493A">
</p>

**Garmahat** is a night-time cold-wave response prototype for Patna. It connects people sleeping outdoors in the cold with reporters, coordinators, volunteers carrying blankets, and night shelters. A report can include a map pin, text, or a voice note; coordinators can follow triage and dispatch through resolution.

It is for cold-night response coordinators, community volunteers, shelter caretakers, and people reporting someone who needs help. This project was built for WeMakeDevs Winter Hacks (17–20 Dec 2026).

## What works today

| Feature | Status |
|---|---|
| Phone simulator | **Simulated phones**, real AWS pipeline (the simulator publishes the End User Messaging Social shaped event through SNS → SQS → Lambda) |
| WhatsApp via AWS End User Messaging Social | **Deployed, blocked by Meta's account restriction** |
| AI triage | **Stub:** deterministic `StubLlmClient`; Bedrock client is built, but model access is not granted |
| Voice notes via Amazon Transcribe | **Real** transcription path |
| Polly spoken replies | **Real** Amazon Polly synthesis path |
| Claim race, dispatch, escalation | **Real** conditional/transactional claims and Step Functions workflow |
| Manual assignment by coordinator | **Real** coordinator assignment with a recorded reason |
| Dashboard and volunteer web view | **Real** deployed web clients and live AWS data path |
| Case trace panel (workflow run, logs link, redacted triage record) | **Real** |
| Caretaker bed updates | **Real** request and voice/text bed update path |
| Volunteer thank-you after outcome | **Real** |
| Surge/drills | **Not shipped** |

“Real” describes implemented AWS-backed behavior; it is not a claim of production readiness. Simulated and stubbed behavior is labelled in the UI.

## Architecture

```mermaid
flowchart LR
  Reporter[Reporter web form] --> APIG[API Gateway]
  Sim[Simulated phones] --> AppSync[AppSync simulator API]
  AppSync --> Inject[Lambda simulator injection]
  WhatsApp[End User Messaging Social\ndeployed, blocked by Meta's restriction] --> SNSIn[SNS inbound topic]
  Inject --> SNSIn
  SNSIn --> SQS[SQS inbound queue + DLQ]
  SQS --> Inbound[Lambda inbound handler]
  APIG --> Inbound
  Inbound --> DDB[DynamoDB CoreTable]
  Inbound --> SFN[Step Functions case workflow]
  SFN --> Worker[Lambda dispatch worker]
  Worker --> Geo[Amazon Location Service routing]
  Worker --> Polly[Amazon Polly]
  SFN --> Transcribe[Amazon Transcribe]
  Worker --> LLM[LlmClient: stub today\nAmazon Bedrock client built, access pending]
  Inbound --> Social[End User Messaging Social outbound]
  Inbound --> Dashboard[AppSync dashboard + volunteer APIs]
  DDB --> Dashboard
  Dashboard --> Web[Amplify hosted web apps]
  Media[S3 media, quarantine, simulator, audio buckets] --> Transcribe
  Cognito[Cognito user pools] --> Dashboard
  KMS[KMS keys] --> DDB
  KMS --> Media
  Secrets[Secrets Manager] --> Inbound
  Events[EventBridge schedules] --> Jobs[Lambda weather + rescore]
  CW[CloudWatch alarms/logs] --> SNSAlarm[SNS alarm topic]
```

## AWS services and why

- **Lambda** runs intake, dispatch, media processing, messaging, APIs, scheduled work, and real-time publishing without always-on servers.
- **DynamoDB** stores cases, reports, parties, volunteer offers, shelter state, and simulator threads in a single-table model.
- **Step Functions** coordinates case decisions, timed offer rounds, escalation, and voice transcription without putting transcripts in workflow payloads.
- **SNS and SQS** buffer inbound channel events and isolate retries; the dead-letter queue has an alarm.
- **AWS End User Messaging Social** is the WhatsApp channel adapter. The integration is deployed but blocked by Meta's account restriction.
- **Amazon Transcribe** turns incoming voice notes into text; **Amazon Polly** synthesizes spoken replies.
- **Amazon S3** holds encrypted media and generated audio with lifecycle expiration.
- **AWS AppSync** serves dashboard, volunteer, and simulator GraphQL operations and subscriptions; **API Gateway** receives public web reports.
- **Amazon Cognito** authenticates staff and volunteers; **AWS Amplify** hosts the web clients.
- **AWS KMS** encrypts data, media, and logs; **Secrets Manager** holds the phone-hash pepper.
- **Amazon Location Service** provides map tiles and route matrix calculations; **EventBridge** schedules weather refresh and rescoring; **CloudWatch** carries logs, metrics, and alarms.

## Run locally

Start DynamoDB Local and run the test suite:

```sh
make dev
make test
```

`make dev` uses Podman to start an in-memory DynamoDB Local container. `make test` runs backend and infrastructure tests. `make synth` renders the CDK stacks without deploying them.

## Deploy

Maintainers with AWS credentials deploy the AWS stacks and web apps using:

```sh
make deploy
make deploy-web
```

Only maintainers with AWS credentials deploy. Contributors should not run deployment commands.

## Limitations

The phone UI is simulated, the AI triage implementation currently uses a deterministic stub, and WhatsApp sends/receives are blocked by Meta's restriction. The prototype has not shipped surge or drill support and is not a substitute for emergency services or a staffed response process. It does not request photos of people being helped. Logs, traces, and workflow payloads are designed to carry IDs rather than phone numbers, transcripts, or images; phone identity is hashed for lookup.

See [CREDITS.md](CREDITS.md) for dependencies, data, and AI tools, and [docs/](docs/) for the [architecture](docs/ARCHITECTURE.md), [demo script](docs/DEMO_SCRIPT.md), and [project writeup](docs/WRITEUP.md).
