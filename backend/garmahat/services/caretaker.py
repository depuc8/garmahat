"""Caretaker messages and conditional escort completion."""

import hashlib
import json
import logging
import os
import re
from datetime import UTC, datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo

from garmahat.adapters.channel import PartyRef
from garmahat.adapters.dynamo import CaseRepository, ConditionFailed, encode
from garmahat.contracts import BedUpdate, InboundMessage
from garmahat.domain.bed_parser import parse_beds, parse_rules
from garmahat.llm import StubLlmClient, from_config
from garmahat.services import medical, messenger
from garmahat.services.case import stamp
from garmahat.services.shelters import ShelterService


def prompt(repo: CaseRepository, table: Any, sid: str, actor: str, request: str) -> bool:
    pk = "SHELTER#" + sid
    site = repo.read_item(pk)
    party = site["caretakerParty"]
    sk = "PROMPT#" + request
    try:
        repo.commit(
            repo.put(pk, sk, actorId=actor, caretakerId=party["id"], at=stamp(repo.clock.now()))
        )
    except ConditionFailed:
        if not repo.read_item(pk, sk):
            raise
    messenger.contact(
        table, party, "caretaker", "volunteer.bed_prompt", request, {"shelter": site["name"]}
    )
    return True


def receive(repo: CaseRepository, table: Any, party: PartyRef, msg: InboundMessage) -> None:
    prefix = "SIMPHONE#" if party.channel == "sim" else "PARTY#"
    sid = repo.read_item(prefix + party.id).get("entityId")
    if not sid:
        return
    site = repo.read_item("SHELTER#" + sid)
    target = site.get("caretakerParty", {})
    if target.get("id") != party.id or target.get("channel") != party.channel:
        return
    if msg.interactive:
        match msg.interactive.id.split("|"):
            case ["H", "R", shelter, cid, "OK" | "NOSPACE" as code] if shelter == sid:
                if re.fullmatch(r"[\w-]+", cid, re.ASCII):
                    arrival(repo, table, sid, cid, code, party.id)
        return
    sent = msg.sent_at or msg.received_at
    rid = hashlib.sha256(msg.channel_message_id.encode()).hexdigest()
    if msg.kind == "text":
        reply(repo, table, site, rid, msg.text or "", sent, "text")
    elif msg.kind == "audio" and msg.media:
        from garmahat.services.intake import start_epoch

        cid = "beds-" + rid
        try:
            repo.commit(
                repo.put(
                    "REPORT#" + rid,
                    reportId=rid,
                    caseId=cid,
                    shelterId=sid,
                    caretakerId=party.id,
                    channel=party.channel,
                    kind="audio",
                    sentAt=stamp(sent),
                    media=msg.media.model_dump(mode="json"),
                )
            )
        except ConditionFailed:
            if repo.read_item("REPORT#" + rid).get("caseId") != cid:
                raise
        start_epoch(cid, 0)


def reply(
    repo: CaseRepository,
    table: Any,
    site: dict,
    rid: str,
    text: str,
    sent: datetime,
    source: Literal["text", "voice"],
) -> None:
    capacity = int(site["capacity"])
    # S5 uses standalone "aaj" where the parser expects "aaj raat".
    text = re.sub(r"^aaj\s+(?!raat\b)", "", text.strip(), flags=re.IGNORECASE)
    # Inspect an unambiguous out-of-range report before the parser discards it.
    count = parse_rules(text, capacity)
    if not count and "out of" not in text.casefold():
        count = parse_rules(text, 9999)
    if not count:
        client = from_config({"llm": json.loads(os.getenv("BED_LLM", "{}"))})
        if isinstance(client, StubLlmClient):
            logging.getLogger(__name__).info("AI: stub reportId=%s", rid)
        last = int(site["freeBeds"]) if "freeBeds" in site else None
        count = parse_beds(text, capacity, last, client)
    key, params = "bed_unknown", {}
    if count:
        result = ShelterService(repo).record_beds(site["id"], count.free_beds, sent, source)
        if result.status == "stale":
            latest = repo.read_item(site["PK"])
            if (
                latest["bedsUpdatedAt"] != stamp(sent.astimezone(UTC))
                or latest["freeBeds"] != count.free_beds
            ):
                return
        if result.status == "capacity":
            key, params = "bed_capacity", {"c": str(result.capacity)}
        else:
            time = sent.astimezone(ZoneInfo("Asia/Kolkata")).strftime("%I:%M %p").lstrip("0")
            key, params = "bed_recorded", {"n": str(count.free_beds), "time": time}
    messenger.contact(table, site["caretakerParty"], "caretaker", "volunteer." + key, rid, params)


def arrival(repo: CaseRepository, table: Any, sid: str, cid: str, code: str, actor: str) -> None:
    pk, sk = "CASE#" + cid, "ARRIVAL#" + sid

    def update(key: str, sort: str, change: str, guard: str, values: dict, **names: str) -> None:
        writes.append(
            {
                "Update": {
                    "TableName": repo.table,
                    "Key": encode({"PK": key, "SK": sort}),
                    "UpdateExpression": change,
                    "ConditionExpression": guard,
                    "ExpressionAttributeValues": encode(values),
                    **({"ExpressionAttributeNames": names} if names else {}),
                }
            }
        )

    for _ in range(4):
        row = repo.read_item(pk, sk)
        if not row:
            return
        if row["state"] not in ("NOTIFIED", "OK"):
            if row["state"] == "NOSPACE" or row.get("clamped"):
                medical.alert(table, repo.read(cid), "NOSPACE")
            return
        n = int(row["people"])
        now = repo.clock.now()
        at = stamp(now)
        state = "ARRIVED" if code == "OK" else "NOSPACE"
        writes = []

        clamped = False
        if code == "OK":
            shelter = "SHELTER#" + sid
            free = int(repo.read_item(shelter)["freeBeds"])
            clamped = free < n
            update(
                shelter,
                "META",
                "SET bedsUpdatedAt=:at, bedsSource=:src, freeBeds="
                + (":zero" if clamped else "freeBeds - :n"),
                "freeBeds < :n" if clamped else "freeBeds = :was AND freeBeds >= :n",
                {
                    ":at": at,
                    ":src": "arrival",
                    ":n": n,
                    **({":zero": 0} if clamped else {":was": free}),
                },
            )
            bed = BedUpdate(
                shelter_id=sid,
                kind="arrival_decrement",
                value=n,
                source="arrival",
                message_time=now,
                recorded_at=now,
                actor={"type": "caretaker", "id": actor},
                case_id=cid,
                resulting_free_beds=max(0, free - n),
                clamped=clamped,
            )
            writes.append(
                repo.put(
                    shelter, f"BED#{at}#{cid}", **bed.model_dump(mode="json", exclude_none=True)
                )
            )
        update(
            pk,
            sk,
            "SET #s=:state, clamped=:clamp, repliedAt=:at",
            "#s IN (:pending,:ok)",
            {":state": state, ":clamp": clamped, ":at": at, ":pending": "NOTIFIED", ":ok": "OK"},
            **{"#s": "state"},
        )
        update(
            "VOL#" + row["volunteerId"],
            "META",
            "SET activeCount=activeCount - :one REMOVE escortCaseId",
            "escortCaseId=:cid AND activeCount>=:one",
            {":cid": cid, ":one": 1},
        )
        writes.append(
            repo.put(
                pk,
                f"EVT#{at}#{sid}",
                at=at,
                actor="caretaker",
                actorId=actor,
                action="shelter." + state.lower(),
                shelterId=sid,
            )
        )
        try:
            repo.commit(*writes)
        except ConditionFailed:
            continue
        if clamped or code == "NOSPACE":
            medical.alert(table, repo.read(cid), "NOSPACE")
        return
    raise RuntimeError("Arrival conflict")
