"""Case workflow decisions. Only identifiers and control fields cross the SFN boundary."""

import json
import math
import os
from datetime import datetime
from typing import Any

import boto3
from botocore.exceptions import ClientError

from garmahat.adapters.dynamo import CaseRepository, encode
from garmahat.domain.case_transitions import UNASSIGNED
from garmahat.testing.clock import SystemClock


def decide(case: dict, now: datetime, event: dict) -> dict:
    """Use the persisted deadlines even after a spurious signal or task retry."""
    result = {
        "caseId": event["caseId"],
        "epoch": event["epoch"],
        "seen": int(case["eventSeq"]),
    }

    def wait(kind: str, deadline: str) -> dict:
        seconds = (datetime.fromisoformat(deadline) - now).total_seconds()
        return dict(
            result, action="WAIT", kind=kind, deadline=deadline, seconds=max(1, math.ceil(seconds))
        )

    state = case["state"]
    if case["dispatchEpoch"] != event["epoch"] or state not in UNASSIGNED:
        return dict(result, action="DONE")
    if "contentUntil" not in case:
        return dict(result, action="INITIALIZE")
    if case.get("incomplete"):
        return dict(result, action="DONE")
    if not case.get("location") and now >= datetime.fromisoformat(case["locationUntil"]):
        return dict(result, action="GIVE_UP")
    if (
        not case.get("triageVersion")
        and case.get("awaiting") == "CONTENT"
        and now < datetime.fromisoformat(case["contentUntil"])
    ):
        return wait("CONTENT", case["contentUntil"])
    if not case.get("triageVersion") or case.get("lastReportId") != case.get("triagedReportId"):
        return dict(result, action="TRIAGE")
    if not case.get("location"):
        if not case.get("reminded"):
            if now >= datetime.fromisoformat(case["remindAt"]):
                return dict(result, action="REMIND")
            return wait("LOCATION", case["remindAt"])
        return wait("LOCATION", case["locationUntil"])
    if state in ("NEW", "NEEDS_INFO"):
        return dict(result, action="DISPATCH")
    if case.get("alertPending"):
        return dict(result, action="ALERT")
    escalating = state == "DISPATCHING"
    if deadline := case.get("roundUntil"):
        if not case["pending"] or now >= datetime.fromisoformat(deadline):
            return dict(result, action="FINISH_ROUND")
        if escalating and now >= datetime.fromisoformat(case["escalateAt"]):
            return dict(result, action="ESCALATE")
        return wait("ROUND", min(deadline, case["escalateAt"]) if escalating else deadline)
    retry = case.get("noVolunteerUntil")
    if escalating and (
        retry
        or case.get("round", 0) >= case["maxRounds"]
        or ("escalateAt" in case and now >= datetime.fromisoformat(case["escalateAt"]))
    ):
        return dict(result, action="ESCALATE")
    if retry and now < datetime.fromisoformat(retry):
        return wait("NO_VOLUNTEER", retry)
    return dict(result, action="OFFER")


def repository() -> CaseRepository:
    return CaseRepository(boto3.client("dynamodb"), os.environ["TABLE_NAME"], SystemClock())


def decision(repo: CaseRepository, event: dict) -> dict:
    cid = event["caseId"]
    # Caretaker audio uses only the transcription loop, without opening a case.
    if event["epoch"] == 0 and cid.startswith("beds-"):
        return {
            "caseId": cid,
            "epoch": 0,
            "reportId": cid[5:],
            "action": "DONE" if "action" in event else "TRANSCRIBE",
        }
    case = repo.read(cid)
    if case.get("roundUntil"):
        prefix = f"OFFER#{case['dispatchEpoch']}#{case['round']}#"
        case["pending"] = any(o["state"] == "PENDING" for o in repo.query(f"CASE#{cid}", prefix))
    result = decide(case, repo.clock.now(), event)
    if result["action"] == "TRIAGE":
        for link in repo.query(f"CASE#{cid}", "REPORT#"):
            rid = link["reportId"]
            report = repo.read_item(f"REPORT#{rid}")
            if (
                report.get("kind") == "audio"
                and report.get("channel") in ("sim", "whatsapp")
                and "transcriptStatus" not in report
            ):
                return dict(result, action="TRANSCRIBE", reportId=rid)
    return result


def decider(event: dict, context: object) -> dict:
    return decision(repository(), event)


def _wake(client: Any, token: str, event: str) -> None:
    try:
        client.send_task_success(taskToken=token, output=json.dumps({"event": event}))
    except ClientError as exc:
        if exc.response["Error"]["Code"] not in (
            "TaskTimedOut",
            "TaskDoesNotExist",
            "InvalidToken",
        ):
            raise


def _update_wait(repo: CaseRepository, cid: str, change: str, guard: str, values: dict) -> bool:
    try:
        repo.client.update_item(
            TableName=repo.table,
            Key=encode({"PK": f"CASE#{cid}", "SK": "META"}),
            UpdateExpression=change,
            ConditionExpression=guard,
            ExpressionAttributeNames={"#w": "wait", **({"#t": "token"} if "#t" in guard else {})},
            ExpressionAttributeValues=encode(values),
        )
    except repo.client.exceptions.ConditionalCheckFailedException:
        return False
    return True


def arm(repo: CaseRepository, client: Any, event: dict) -> None:
    wait = {key: event[key] for key in ("kind", "token", "seen")}
    if not _update_wait(
        repo,
        event["caseId"],
        "SET #w = :wait",
        "eventSeq = :seen",
        {":seen": wait["seen"], ":wait": wait},
    ):
        _wake(client, wait["token"], "EVENT_SEQ_MOVED")


def arm_wait(event: dict, context: object) -> None:
    arm(repository(), boto3.client("stepfunctions"), event)


def signal(case_id: str, *, repo: CaseRepository | None = None, client: Any = None) -> None:
    repo = repo or repository()
    if wait := repo.read(case_id).get("wait"):
        _wake(client or boto3.client("stepfunctions"), wait["token"], "CASE_CHANGED")
        _update_wait(repo, case_id, "REMOVE #w", "#w.#t = :t", {":t": wait["token"]})


def notify(event: dict, context: object) -> None:
    """Only accept a case ID. Callback tokens come from the consistent case read."""
    signal(event["caseId"])


def request_signal(case_id: str) -> None:
    """For intake and other writers without direct callback permission."""
    result = boto3.client("lambda").invoke(
        FunctionName=os.environ["CASE_SIGNAL_ARN"],
        Payload=json.dumps({"caseId": case_id}).encode(),
    )
    if "FunctionError" in result:
        raise RuntimeError("Case signal failed")
