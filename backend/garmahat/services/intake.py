"""One transaction per inbound report, with replayable delivery after commit."""

import hashlib
import json
import logging
import math
import os
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import boto3
from ulid import ULID

from garmahat.adapters.channel import OutboundMessage, PartyRef
from garmahat.adapters.delivery import deliver_once
from garmahat.adapters.dynamo import CaseRepository, ConditionFailed, encode
from garmahat.adapters.geocode import CoordinateGeocoder, Geocoder, locate
from garmahat.adapters.sim import SimAdapter
from garmahat.contracts import EventEnvelope, InboundMessage
from garmahat.domain.case_transitions import UNASSIGNED
from garmahat.domain.entities import Case
from garmahat.services import caretaker, messenger, parties, workflow
from garmahat.services.case import CaseService, stamp

WINDOW = timedelta(minutes=10)
PHONE = re.compile(r"\+?(?:\d[ ()-]*){9,14}\d")
DEFAULT_GEOCODER = CoordinateGeocoder()
NEW_REPORT = re.compile(r"\b(ek\s+aur|dusra|another\s+one)\b|एक और|दूसरा", re.IGNORECASE)


def on_case_event(event: EventEnvelope) -> None:
    """The outbox receipt is only completed after the start or callback succeeds."""
    if not os.getenv("CASE_WORKFLOW_ARN"):
        return
    cid = event.payload["case_id"]
    if event.type != "case.created":
        workflow.request_signal(cid)
        return
    # Creation always starts epoch one, even if the original delivery is replayed.
    start_epoch(cid, 1)


def start_epoch(cid: str, epoch: int) -> None:
    arn = os.environ["CASE_WORKFLOW_ARN"]
    client = boto3.client("stepfunctions")
    try:
        client.start_execution(
            stateMachineArn=arn,
            name=f"{cid}-{epoch}",
            input=json.dumps({"caseId": cid, "epoch": epoch}),
        )
    except client.exceptions.ExecutionAlreadyExists:
        pass


def _distant(first: dict, point: dict) -> bool:
    lat1, lat2 = (math.radians(float(p["lat"])) for p in (first, point))
    delta = math.radians(float(first["lng"] - point["lng"]))
    a = (
        math.sin((lat1 - lat2) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(delta / 2) ** 2
    )
    return a > math.sin(300 / (2 * 6371000)) ** 2


def _session(
    table: Any, repo: CaseRepository, party: PartyRef, text: str, location: dict, now: datetime
) -> tuple[Case | None, str, dict]:
    pk = f"SESSION#{party.channel}#{party.id}"
    old = table.get_item(Key={"PK": pk, "SK": "META"}, ConsistentRead=True).get("Item")
    case = None
    point = location.get("point")
    if (
        old
        and old["caseOpen"]
        and old["lastMessageAt"] >= stamp(now - WINDOW)
        and not NEW_REPORT.search(text)
        and not (point and old.get("firstPoint") and _distant(old["firstPoint"], point))
    ):
        current = repo.get(old["caseId"])
        if current.state in UNASSIGNED:
            case = current
    cid = case.case_id if case else str(ULID())
    write = repo.put(
        pk,
        caseId=cid,
        caseOpen=True,
        lastMessageAt=stamp(now),
        msgCount=old["msgCount"] + 1 if case else 1,
        firstPoint=(old.get("firstPoint") if case else None) or point,
        ttl=int((now + WINDOW).timestamp()) + 1,
    )
    if old:
        # Compare the full decision snapshot, even when replacing an expired session.
        write["Put"].update(
            ConditionExpression="caseId = :id AND lastMessageAt = :at AND msgCount = :n AND caseOpen = :open",
            ExpressionAttributeValues=encode(
                {
                    ":id": old["caseId"],
                    ":at": old["lastMessageAt"],
                    ":n": old["msgCount"],
                    ":open": old["caseOpen"],
                }
            ),
        )
    return case, cid, write


def record(
    message: InboundMessage,
    party: PartyRef,
    party_write: dict,
    table: Any,
    repo: CaseRepository,
    geocoder: Geocoder,
    *,
    related: Callable[[EventEnvelope], tuple[dict, ...]] = lambda _: (),
    report_fields: dict | None = None,
) -> EventEnvelope:
    report_id = hashlib.sha256(message.channel_message_id.encode()).hexdigest()
    pk = "REPORT#" + report_id
    location = {}
    service = CaseService(repo)
    for _ in range(5):
        # A worker can lose its lease between the transaction and acknowledgement.
        saved = table.get_item(Key={"PK": pk, "SK": "META"}, ConsistentRead=True).get("Item")
        if saved:
            event = EventEnvelope.model_validate(saved["event"])
            if event.actor.ref != party.id or saved["channel"] != party.channel:
                raise ValueError("Conflicting message sender")
            return event
        if message.location and not location:
            location = locate(message.location, geocoder)
        now = repo.clock.now()
        if party.channel == "web":
            case, cid, session_writes = None, str(ULID()), ()
        else:
            case, cid, session = _session(table, repo, party, message.text or "", location, now)
            session_writes = (session,)
        event = EventEnvelope(
            spec_version="1.0",
            event_id=str(ULID()),
            type="case.content_added" if case else "case.created",
            occurred_at=now,
            source=f"channel.{party.channel}",
            mode="real",
            city_id="patna",
            actor={"type": "reporter", "ref": party.id},
            idempotency_key=f"intake:{report_id}",
            correlation={"case_id": cid, "report_id": report_id},
            payload={"case_id": cid, "report_id": report_id},
        )
        content = message.model_dump(include={"kind", "text", "media"}, exclude_none=True)
        if message.text:
            content["text"] = PHONE.sub("[phone]", message.text)
        if location:
            content["location"] = location
        report = repo.put(
            pk,
            caseId=cid,
            reportId=report_id,
            channel=party.channel,
            **(
                {"noticeLanguage": party.language}
                if message.kind == "audio" and party.channel != "web"
                else {}
            ),
            receivedAt=stamp(message.received_at),
            event=event.model_dump(mode="json", exclude_none=True),
            ttl=int(now.timestamp()) + 30 * 86400,
            **content,
            **(report_fields or {}),
        )
        link = repo.put(f"CASE#{cid}", f"REPORT#{stamp(now)}#{report_id}", reportId=report_id)
        writes = (*session_writes, report, link, party_write, *related(event))
        try:
            if case:
                service.transition(case, event, related=writes, location=location)
            else:
                reporter = repo.put(f"CASE#{cid}", f"REPORTER#{party.id}", channel=party.channel)
                # 08:00 IST is 02:30 UTC.
                night = (now.astimezone(UTC) - timedelta(hours=2, minutes=30)).date()
                service.create(
                    cid,
                    event,
                    night=night.isoformat(),
                    awaiting=(
                        None
                        if party.channel == "web" and message.kind != "location"
                        else "CONTENT"
                        if location
                        else "LOCATION"
                    ),
                    location=location,
                    related=(*writes, reporter),
                )
            return event
        except ConditionFailed:
            # Another message won the session or advanced the case. Re-read both.
            continue
    raise RuntimeError("Intake contention")


def handle(
    message: InboundMessage,
    *,
    table: Any,
    repo: CaseRepository,
    pepper: bytes,
    geocoder: Geocoder = DEFAULT_GEOCODER,
) -> str | None:
    if message.kind == "image":
        digest = hashlib.sha256(message.channel_message_id.encode()).hexdigest()
        logging.getLogger(__name__).info("media.image_discarded messageId=%s", digest)
        return None
    if message.interactive and message.interactive.id.startswith("H|"):
        party, write = parties.resolve(table, repo, message, pepper)
        if party.role in ("shelter", "caretaker"):
            repo.commit(write)
            caretaker.receive(repo, table, party, message)
        return None
    fields = None
    if message.kind == "button_reply" and message.interactive:
        # F|<mode>|<case>|RESP|<Y|N|U>: the answer is stored as a report so triage re-runs.
        parts = message.interactive.id.split("|")
        if (
            len(parts) != 5
            or parts[0] != "F"
            or parts[3] != "RESP"
            or parts[4] not in ("Y", "N", "U")
        ):
            return None
        title = message.interactive.title or parts[4]
        message = message.model_copy(update={"kind": "text", "text": title})
        fields = {"question": "RESP", "answer": parts[4]}
    if message.kind not in ("text", "location", "audio"):
        return None
    party, write = parties.resolve(table, repo, message, pepper)
    if party.role in ("shelter", "caretaker") and not fields:
        repo.commit(write)
        caretaker.receive(repo, table, party, message)
        return None
    if party.role != "reporter":
        if party.channel == "whatsapp":
            repo.commit(write)
        return None
    event = record(message, party, write, table, repo, geocoder, report_fields=fields)
    cid = event.payload["case_id"]
    if party.channel == "sim" and event.type == "case.created":
        case = repo.get(cid)
        keys = ["reporter.ack"]
        if case.awaiting:
            keys.append("reporter.ask_" + case.awaiting.lower())
        for key in keys:
            reply = OutboundMessage(
                party,
                key,
                f"{cid}:{key}",
                case_ref=case.short_ref,
                interaction="location_request" if key == "reporter.ask_location" else None,
            )
            messenger.send(reply, table, {"sim": SimAdapter(table)})
    publish(table, event)
    return cid


def publish(table: Any, event: EventEnvelope) -> None:
    deliver_once(table, f"CASE_EVENT#{event.event_id}", lambda: on_case_event(event))
