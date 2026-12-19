# Architecture

Garmahat is deployed as AWS CDK stacks in `ap-south-1`. The public report form enters through API Gateway and a Lambda handler. WhatsApp events are intended to enter through AWS End User Messaging Social. The simulator instead constructs an End User Messaging Social shaped event and publishes it through the same SNS → SQS → inbound Lambda path. That WhatsApp integration is deployed but blocked by Meta's account restriction. The phone UI itself is simulated; it does not use a real handset or send a real WhatsApp message.

## Components

- **Reporter web app** submits a location, optional text, and voice note. API Gateway and Lambda validate input and store report/case state.
- **Inbound processing** normalizes channel messages, hashes phone identity, stores redacted message data, and starts a case workflow.
- **Case workflow** is an AWS Step Functions Standard state machine. Lambda tasks decide actions, update dispatch state, wait for timed offer rounds, and start/poll transcription when the report contains audio. Workflow inputs are case, report, and epoch identifiers; transcript/audio content stays out of state payloads.
- **Dashboard and volunteer web views** use AppSync GraphQL operations backed mostly by DynamoDB resolvers. The dashboard tracks reports, cases, shelters, and offers; volunteers see and accept offers and update progress.
- **Media and voice** use S3 for incoming media, quarantine, simulator uploads, transcripts, and generated audio; Amazon Transcribe processes voice notes and Amazon Polly creates spoken replies.
- **Scheduled work** uses EventBridge to invoke Lambda for weather refresh and case rescoring. CloudWatch alarms publish through SNS.

## Data model

`CoreTable` is the operational single table. Its primary key is string `PK` plus string `SK`, with `GSI1` through `GSI4` for access patterns. Representative item families include:

| Item | Key pattern |
|---|---|
| Case | `PK=CASE#<caseId>`, `SK=META` |
| Report | `PK=REPORT#<reportId>`, `SK=META` |
| Case event | `PK=CASE#<caseId>`, `SK=EVT#...` |
| Offer | `PK=CASE#<caseId>`, `SK=OFFER#...` |
| Volunteer | `PK=VOL#<volunteerId>`, `SK=META` |
| Shelter | `PK=SHELTER#<shelterId>`, `SK=META` |
| Party identity | `PK=PARTY#<phoneHash>`, `SK=META` |
| Simulator phone/thread | `PK=SIMPHONE#<phoneId>`, `SK=META` or `MSG#...` |
| One-time volunteer auth | `PK=AUTH#<tokenHash>`, `SK=META` |

The table also uses GSI keys (`GSI1PK`/`GSI1SK` through `GSI4PK`/`GSI4SK`) for open cases, on-duty volunteers, and pending offers. A separate `DrillTable` is provisioned, but surge/drill behavior is not shipped.

## Claim race and dispatch

When volunteers accept an offer, the claim service submits a DynamoDB transaction. It conditionally changes the offer only if it is still pending and unexpired, changes the case only if it is still in a claimable state/version, checks volunteer duty/capacity, and writes assignment/event records. DynamoDB commits all of those writes or none. If two volunteers tap at once, only one transaction can satisfy the conditions; the other tap is refused as a lost race. The UI can show which volunteer claimed first.

The Step Functions workflow repeatedly asks a decider what to do, applies work through a Lambda worker, and waits on task tokens for offer deadlines. Timeout leads back to decision and another dispatch round or escalation. Audio reports take the transcription branch; the workflow polls Transcribe by job ID, then proceeds with the collected result without placing transcript text in state input.

## Simulator and event path

A simulated phone sends through the dashboard's authenticated AppSync simulator API. A Lambda injector validates the simulated phone and request, writes its simulator thread event, and publishes an event shaped like the End User Messaging Social channel event to SNS. SNS wraps that event in its subscription envelope and delivers it to SQS; the queue triggers the inbound Lambda. This exercises the AWS message pipeline without claiming that the phone or WhatsApp channel is real. On the deployed WhatsApp path, End User Messaging Social publishes to the same topic; Meta's account restriction currently blocks live channel operation.

## Concurrency and privacy

The AWS account permits 10 concurrent Lambda executions. The inbound SQS event source sets `maxConcurrency: 2`; DynamoDB stream event mappings set `parallelizationFactor: 1`. This limits those consumers and leaves room for other functions in the small account.

Logs, traces, and Step Functions payloads are intended to contain identifiers only, not phone numbers, transcripts, or images. Phone identity is represented using a keyed hash; encrypted phone material is kept separately where replies require it. Text is redacted before it is retained in operational records. The system does not ask reporters to photograph people being helped. S3 buckets are encrypted and have lifecycle expiry policies.
