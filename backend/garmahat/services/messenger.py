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
    # People read the short reference (GM-0042); button IDs keep the case ID.
    shown = dict(params, case_id=params["case_ref"]) if "case_ref" in params else params
    body = entry[lang].format_map(shown)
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
    rendered = render(msg)
    if channel == "whatsapp":
        to = whatsapp_number(number or "")
        if not window_open(party.last_message_at, now or datetime.now(UTC)):
            if msg.key != "volunteer.bed_prompt":
                raise PermissionError("WhatsApp service window closed")
            rendered = Rendered(
                "template",
                {
                    "name": "gm_bed_prompt_v1",
                    "language": {"code": "hi" if party.language.startswith("hi") else "en"},
                    "components": [
                        {
                            "type": "body",
                            "parameters": [{"type": "text", "text": msg.params["shelter"]}],
                        }
                    ],
                },
            )
    adapter = adapters[channel]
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
            # Older audio reports stored their own return number.
            legacy = report.get("noticePhoneEnc")
            cipher = legacy or repo.read_item(f"PARTY#{actor}")["phoneEnc"]
            adapter, number = _whatsapp(actor, cipher, legacy=bool(legacy))
        send(
            OutboundMessage(party, "reporter.voice_cut", f"{rid}:voice_cut"),
            table,
            {channel: adapter},
            number=number,
        )
    except Exception:  # noqa: BLE001 - never expose message or recipient in task errors
        raise RuntimeError("Voice cut notice delivery failed") from None


def _whatsapp(actor: str, ciphertext: str, *, legacy: bool = False) -> tuple[EumSocialAdapter, str]:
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
            CiphertextBlob=b64decode(ciphertext),
            EncryptionContext={"purpose": "voice-cut-notice", "reporterId": actor}
            if legacy
            else {"purpose": "messaging", "partyId": actor},
        )["Plaintext"]
        .decode()
    )
    return adapter, number


def contact(table: Any, party: dict, role: str, key: str, oid: str, params: dict) -> str:
    pid, channel = party["id"], party["channel"]
    receipt = f"{oid}:{key}:{pid}"
    if channel == "whatsapp":
        event = {"actor": pid, "role": role, "key": key, "receipt": receipt, "params": params}
        result = boto3.client("lambda").invoke(
            FunctionName=os.environ["MESSENGER_ARN"], Payload=json.dumps(event).encode()
        )
        if "FunctionError" in result:
            raise RuntimeError("Message delivery failed")
    if channel == "sim":
        row = table.get_item(Key={"PK": f"SIMPHONE#{pid}", "SK": "META"}, ConsistentRead=True)[
            "Item"
        ]
        recipient = PartyRef(pid, role, "sim", row["language"])
        send(OutboundMessage(recipient, key, receipt, params), table, {"sim": SimAdapter(table)})
    shown = dict(params, case_id=params["case_ref"]) if "case_ref" in params else params
    return CATALOGUE[key]["en"].format_map(shown)


def handler(event: dict, context: object) -> None:
    if "reportId" in event:
        return voice_cut_notice(event, context)
    try:
        repo = repository()
        actor = event["actor"]
        row = repo.read_item(f"PARTY#{actor}")
        if not row.get("phoneEnc") or not os.environ["WHATSAPP_ORIGIN"]:
            return
        last = datetime.fromisoformat(row["lastMessageAt"]) if row.get("lastMessageAt") else None
        if event["key"] != "volunteer.bed_prompt" and not window_open(last, repo.clock.now()):
            return
        party = PartyRef(actor, event["role"], "whatsapp", row["language"], last)
        msg = OutboundMessage(party, event["key"], event["receipt"], event["params"])
        adapter, number = _whatsapp(actor, row["phoneEnc"])
        send(
            msg, boto3.resource("dynamodb").Table(repo.table), {"whatsapp": adapter}, number=number
        )
    except Exception:  # noqa: BLE001 - do not expose message or recipient
        raise RuntimeError("Message delivery failed") from None
