import json
import os
from base64 import b64decode
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from importlib.resources import files
from typing import Any

import boto3

from garmahat.adapters.channel import ChannelAdapter, OutboundMessage, PartyRef, Rendered
from garmahat.adapters.delivery import deliver_once
from garmahat.adapters.eum_social import EumSocialAdapter, whatsapp_number
from garmahat.adapters.fake import FakeAdapter
from garmahat.adapters.sim import SimAdapter
from garmahat.contracts import EventEnvelope
from garmahat.services.parties import language
from garmahat.services.workflow import repository

CATALOGUE = json.loads(files("garmahat.i18n").joinpath("catalogue.json").read_text())


def render(msg: OutboundMessage) -> Rendered:
    entry = CATALOGUE[msg.key]
    lang = "hi-Deva" if msg.to.language == "hi" else msg.to.language
    params = dict(msg.params, mode="R" if msg.mode == "real" else f"D.{msg.drill_id}")
    body = entry[lang].format_map(params)
    if msg.interaction == "location_request":
        return Rendered("location_request", {"body": body})
    if entry["kind"] == "text":
        return Rendered("text", {"text": body})
    menu = entry["kind"] == "list"
    key = "rows" if menu else "buttons"
    payload = {
        "body": body,
        key: [
            {"id": item["id"].format_map(params), "title": item["title"][lang]}
            for item in entry[key]
        ],
    }
    if menu:
        payload["button"] = {"en": "Choose", "hi-Deva": "चुनें", "hi-Latn": "Chunein"}[lang]
    return Rendered("interactive_list" if menu else "interactive_buttons", payload)


def window_open(last: datetime | None, now: datetime) -> bool:
    return last is not None and timedelta(0) <= now - last < timedelta(hours=24)


def send(
    msg: OutboundMessage,
    table: Any,
    adapters: Mapping[str, ChannelAdapter],
    *,
    number: str | None = None,
    now: datetime | None = None,
) -> str | None:
    party = msg.to
    channel, to = party.channel, party.id
    if (
        not msg.dedup_key
        or msg.mode not in ("drill", "real")
        or bool(msg.drill_id) != (msg.mode == "drill")
    ):
        raise ValueError("Invalid delivery identity")
    if msg.mode == "drill":
        if party.role == "reporter":
            channel = "fake"
            if not isinstance(adapters[channel], FakeAdapter):
                raise PermissionError("Drill reporter requires fake adapter")
        elif party.role != "volunteer" or party.drill_opt_in is not True:
            raise PermissionError("Drill delivery forbidden")
    if channel == "whatsapp":
        to = whatsapp_number(number or "")
        if not window_open(party.last_message_at, now or datetime.now(UTC)):
            raise PermissionError("WhatsApp service window closed")
    adapter = adapters[channel]
    rendered = render(msg)
    return deliver_once(
        table, f"OUTMSG#{msg.dedup_key}", lambda: adapter.send(to, rendered, msg.case_ref)
    )


def voice_cut_notice(event: dict, context: object) -> None:
    """Resolve the recipient inside the messenger boundary."""
    try:
        repo = repository()
        cid, rid = event["caseId"], event["reportId"]
        report = repo.read_item(f"REPORT#{rid}")
        if report.get("caseId") != cid or not report.get("transcriptCut"):
            return
        actor = EventEnvelope.model_validate(report["event"]).actor.ref
        channel = report["channel"]
        lang = language(report.get("text", ""), report.get("noticeLanguage", "en"))
        party = PartyRef(
            actor, "reporter", channel, lang, datetime.fromisoformat(report["receivedAt"])
        )
        table = boto3.resource("dynamodb").Table(repo.table)
        if channel == "sim":
            adapter, number = SimAdapter(table), None
        else:
            adapter = EumSocialAdapter(
                boto3.client("socialmessaging"),
                os.environ["WHATSAPP_ORIGIN"],
                os.environ["WHATSAPP_META_VERSION"],
                "",
            )
            number = (
                boto3.client("kms")
                .decrypt(
                    KeyId=os.environ["NOTICE_PII_KEY_ARN"],
                    CiphertextBlob=b64decode(report["noticePhoneEnc"]),
                    EncryptionContext={"purpose": "voice-cut-notice", "reporterId": actor},
                )["Plaintext"]
                .decode()
            )
        send(
            OutboundMessage(party, "reporter.voice_cut", f"{rid}:voice_cut"),
            table,
            {channel: adapter},
            number=number,
        )
    except Exception:  # noqa: BLE001 - never expose message or recipient in task errors
        raise RuntimeError("Voice cut notice delivery failed") from None
