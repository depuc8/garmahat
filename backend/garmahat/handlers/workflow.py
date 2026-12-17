"""Run one guarded action. Always return to the decider on contention."""

import json
import os
from typing import Any

import boto3
from ulid import ULID

from garmahat.adapters.delivery import deliver_once
from garmahat.adapters.dynamo import CaseRepository, ConditionFailed
from garmahat.contracts import EventEnvelope
from garmahat.domain.entities import Case
from garmahat.services import dispatch, medical, workflow_intake
from garmahat.services.case import CaseService
from garmahat.services.conversations import Conversations
from garmahat.services.workflow import repository


def apply(repo: CaseRepository, table: Any, event: dict) -> None:
    cid, action = event["caseId"], event["action"]
    meta = repo.read(cid)
    case = Case.model_validate(meta)
    if case.dispatch_epoch != event["epoch"]:
        return
    if case.event_seq != event["seen"]:
        # Redelivery after commit: finish any unsent, still-pending invitations.
        if action == "OFFER" and case.state in ("DISPATCHING", "ESCALATED"):
            Conversations(repo, table).send_round(meta)
        return
    match action:
        case "INITIALIZE":
            workflow_intake.initialize(repo, case)
        case "TRIAGE":
            # The keyword scan, advice and alert come first and never depend on the model.
            case = medical.advise(repo, table, case, meta)
            workflow_intake.triage(repo, case, int(meta.get("triageVersion", 0)) + 1)
        case "REMIND" | "GIVE_UP":
            workflow_intake.location_timeout(repo, table, case, final=action == "GIVE_UP")
        case "DISPATCH" | "ESCALATE":
            envelope = EventEnvelope(
                spec_version="1.0",
                event_id=str(ULID()),
                type="case." + action.lower(),
                occurred_at=repo.clock.now(),
                source="workflow.case",
                mode=case.mode,
                city_id=case.city_id,
                actor={"type": "system"},
                correlation={"case_id": cid},
                idempotency_key=f"{cid}:{action}:{case.event_seq}",
                payload={"case_id": cid},
            )
            target = "DISPATCHING" if action == "DISPATCH" else "ESCALATED"
            CaseService(repo).transition(case, envelope, target)
        case "OFFER":
            dispatch.offer_round(repo, case, meta)
            Conversations(repo, table).send_round(repo.read(cid))
        case "FINISH_ROUND":
            dispatch.expire_round(repo, case, meta)
        case "ALERT":

            def publish() -> str:
                return boto3.client("sns").publish(
                    TopicArn=os.environ["ALARM_TOPIC"],
                    Message=json.dumps({"caseId": cid, "epoch": case.dispatch_epoch}),
                )["MessageId"]

            deliver_once(table, f"ALERT#{cid}#{case.dispatch_epoch}", publish)
            repo.commit(repo.update(case, {"state": case.state, "alertPending": None}))
        case _:
            raise ValueError("Unknown workflow action")


def handler(event: dict, context: object) -> None:
    try:
        repo = repository()
        apply(repo, boto3.resource("dynamodb").Table(repo.table), event)
    except ConditionFailed:
        return
    except Exception:  # noqa: BLE001 - sanitize all task failures
        # Validation errors can include raw input. Never put them in execution history.
        raise RuntimeError("Case workflow action failed") from None
