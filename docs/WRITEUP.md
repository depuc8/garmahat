# Garmahat: coordinating cold-night help

## Problem

During cold waves in north Indian cities, people sleep outside in dangerous conditions. Help may be available from volunteers and night shelters, but at 2 a.m. reports, blanket offers, bed availability, and follow-up are often not coordinated in one place. A passer-by may not know whom to contact. A volunteer may not know which case needs help first. A shelter may have beds but lack a current way to share that information. Garmahat is a prototype for making these steps visible and coordinated.

## Who it is for

Garmahat is designed for four roles: passers-by who report someone who may need help, volunteers who can bring blankets, shelter caretakers who share bed availability, and a city coordinator who monitors cases and assigns help. It supports a coordinated response; it does not replace emergency services or a staffed response team.

## What we built

A reporter can send a location pin with a voice note or text in Hindi, Hinglish, or English. The public report form and the simulated phone interface feed the same case workflow. The interface labels simulated phone interactions clearly.

Reports enter triage and appear in a live dashboard. The system can offer a case to nearby available volunteers. A race-safe claim means that when two volunteers accept at nearly the same time, only one assignment succeeds. If offers go unanswered, the workflow can escalate. A coordinator can also assign a volunteer manually and record a reason.

Medical red flags receive urgent handling and immediate safety advice to contact emergency help and keep the person safe while assistance is arranged. Shelter caretakers can update available beds by voice or text. When a case outcome is recorded, the reporter can receive a spoken Hindi response. Volunteers also receive a thank-you after an outcome. Coordinators can follow the case trace panel, which shows the workflow run, a logs link, and a redacted triage record.

## How AWS is used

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

## Honest status

Phones are simulated because Meta restricted the WhatsApp Business account. WhatsApp messages are not being delivered. AI triage runs on a deterministic stub because Bedrock model access was not granted in time. The Bedrock client is built behind the same interface as the stub, but it is not the active triage path. Lambda concurrency is limited by the account to 10 concurrent executions; the inbound queue is configured to consume conservatively. These limits make this a prototype, not a production service. Surge and drill support have not shipped.

## AI tools used

Claude Code (Anthropic) was used as orchestrator on Claude Opus 5.5 for planning, review, merging, and deploys, and as a worker on Claude Sonnet 5.5 for web apps. OpenAI Codex (CLI) handled backend and infrastructure work; models used are recorded in CREDITS.md. Paradev provided multi-agent orchestration with one Git worktree per task. The AWS API MCP server supported read-only AWS checks by the orchestrator. Claude and ChatGPT chat assistants supported pre-event planning and the design document.

## Credits and licence

Garmahat is licensed under the MIT License. Credits for libraries, data, maps, synthetic test audio, and AI tools are listed in [CREDITS.md](../CREDITS.md).
