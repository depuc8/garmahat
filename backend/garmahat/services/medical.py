"""Instant medical path (S7, §6.9): the keyword scan runs before and without the model.

A strong cue sends the reviewed emergency advice and the coordinator alert at once, each exactly
once per case. A weak cue asks RESP once. Only IDs and flag codes reach the logs.
"""

import json
import logging
import os
from dataclasses import dataclass
from typing import Any

import boto3

from garmahat.adapters.delivery import deliver_once
from garmahat.adapters.dynamo import CaseRepository
from garmahat.domain.entities import Case
from garmahat.domain.keywords import normalise, scan
from garmahat.services import messenger
from garmahat.services.case import stamp

LOG = logging.getLogger(__name__)
BUTTONS = {"Y": "yes", "N": "no", "U": "unknown"}
# Whole replies only, so "kambal nahi" is never read as an answer to RESP.
REPLIES = {
    "yes": {"haan", "han", "yes", "ji", "हाँ", "हां", "हा"},
    "no": {"nahi", "nahin", "no", "नहीं"},
    "unknown": {"pata nahi", "pata nahi hai", "maloom nahi", "not sure", "पता नहीं"},
}


@dataclass(frozen=True)
class Cues:
    red: tuple[str, ...]
    weak: bool
    resp: str | None


def reports(repo: CaseRepository, case_id: str) -> list[dict]:
    """Every report of the case in chronological order."""
    links = repo.query(f"CASE#{case_id}", "REPORT#")
    return [repo.read_item(f"REPORT#{link['reportId']}") for link in links]


def _is_resp(question: str) -> bool:
    entry = messenger.CATALOGUE["reporter.followup.RESP"]
    prompts = (entry[lang].partition("?")[0] for lang in ("en", "hi-Latn", "hi-Deva"))
    return question == "RESP" or any(question.strip().startswith(p) for p in prompts)


def answer(rows: list[dict], asked_at: str | None) -> str | None:
    """The reporter's latest answer to RESP: yes, no or unknown."""
    result = None
    for row in rows:
        if row.get("question") and _is_resp(row["question"]):
            choice = BUTTONS.get(row.get("answer", ""))
            text = " ".join(normalise(row.get("text") or ""))
            choice = choice or next((k for k, v in REPLIES.items() if text in v), None)
        elif row.get("question"):
            continue  # An answer to KIDS or COUNT.
        elif asked_at and row.get("receivedAt", "") >= asked_at and row.get("text"):
            # A typed or spoken reply instead of a button.
            text = " ".join(normalise(row["text"]))
            choice = next((k for k, v in REPLIES.items() if text in v), None)
        else:
            continue
        result = choice or result
    return result


def cues(rows: list[dict], asked_at: str | None = None) -> Cues:
    text = "\n".join(row.get("text") or "" for row in rows)
    resp = answer(rows, asked_at)
    triage = scan(text, resp=resp)
    return Cues(tuple(triage.facts.medical_red_flags), triage.weak, resp)


def _tell(repo: CaseRepository, table: Any, meta: dict, key: str) -> None:
    """Message every WhatsApp or simulated reporter of the case. Web reporters poll their page."""
    if meta["mode"] != "real":
        return
    params = {"case_id": meta["caseId"], "case_ref": meta["shortRef"]}
    for link in repo.query(meta["PK"], "REPORTER#"):
        party = {"channel": link["channel"], "id": link["SK"].removeprefix("REPORTER#")}
        if party["channel"] != "web":
            # The receipt is {case}:{key}:{party}: one message per reporter and case.
            messenger.contact(table, party, "reporter", key, meta["caseId"], params)


def alert(table: Any, meta: dict, kind: str) -> None:
    def publish() -> str:
        message = {"caseId": meta["caseId"], "caseRef": meta["shortRef"], "kind": kind}
        return boto3.client("sns").publish(
            TopicArn=os.environ["ALARM_TOPIC"], Message=json.dumps(message)
        )["MessageId"]

    deliver_once(table, f"ALERT#{meta['caseId']}#{kind}", publish)


def advise(repo: CaseRepository, table: Any, case: Case, meta: dict) -> Case:
    """Scan, then advise, alert or ask. Safe to repeat: every send is deduplicated."""
    cid, found = case.case_id, cues(reports(repo, case.case_id), meta.get("respAskedAt"))
    changes: dict = {"state": case.state}
    if found.red:
        if not meta.get("adviceAt"):
            _tell(repo, table, meta, "reporter.emergency_advice")
            if meta["mode"] == "real":
                alert(table, meta, "MEDICAL")
            changes["adviceAt"] = stamp(repo.clock.now())
        if sorted(found.red) != sorted(meta.get("redFlags", [])):
            LOG.info("triage.red_flag caseId=%s flags=%s", cid, ",".join(found.red))
        changes.update(redFlags=list(found.red), medicalFlag=True, urgencyLevel="CRITICAL")
    elif found.weak and found.resp is None and not meta.get("respAskedAt"):
        _tell(repo, table, meta, "reporter.followup.RESP")
        LOG.info("triage.weak_cue caseId=%s", cid)
        changes["respAskedAt"] = stamp(repo.clock.now())
    if len(changes) > 1:
        repo.commit(repo.update(case, changes))
        return repo.get(cid)
    return case
