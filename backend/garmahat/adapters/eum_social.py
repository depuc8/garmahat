import hmac
import json
import re
from collections.abc import Callable
from datetime import UTC, datetime

from botocore.client import BaseClient
from ulid import ULID

from garmahat.contracts.envelope import EventEnvelope
from garmahat.contracts.inbound_message import InboundMessage

from .channel import ChannelAdapter, Rendered

FAKE = re.compile(r"91000000[0-9]{4}")


def whatsapp_number(number: str) -> str:
    digits = number.replace(" ", "").removeprefix("+")
    if not re.fullmatch("[1-9][0-9]{6,14}", digits) or FAKE.fullmatch(digits):
        raise ValueError("Invalid or simulated WhatsApp recipient")
    return digits


def _content(m: dict) -> dict:
    kind = m["type"]
    if kind == "text":
        return {"kind": kind, "text": m[kind]["body"]}
    if kind == "location":
        loc = m[kind]
        return {
            "kind": kind,
            "location": {
                "lat": loc["latitude"],
                "lng": loc["longitude"],
                "name": loc.get("name"),
                "address": loc.get("address"),
                "source": "whatsapp_pin",
            },
        }
    if kind in ("audio", "image"):
        media = m[kind]
        return {
            "kind": kind,
            "media": {
                "channel_media_id": media["id"],
                "mime_type": media["mime_type"],
                "is_voice": media.get("voice", False),
            },
        }
    if kind == "interactive" and (reply := m[kind]["type"]) in ("button_reply", "list_reply"):
        item = m[kind][reply]
        return {
            "kind": reply,
            "interactive": {
                "id": item["id"],
                "title": item.get("title"),
                "context_message_id": m.get("context", {}).get("id"),
            },
        }
    return {"kind": "unsupported"}


def parse(
    raw: dict, pepper: bytes, encrypt: Callable[[str, str], str | None] | None = None
) -> list[InboundMessage | EventEnvelope]:
    """Accept a single SQS record, SNS notification or unwrapped EUM event."""
    if "body" in raw:
        raw = json.loads(raw["body"])
    if "Message" in raw:
        raw = json.loads(raw["Message"])
    entry = json.loads(raw["whatsAppWebhookEntry"])
    received = raw.get("message_timestamp", datetime.now(UTC))
    events: list[InboundMessage | EventEnvelope] = []
    for change in entry["changes"]:
        value = change["value"]
        if change["field"] != "messages" or value["messaging_product"] != "whatsapp":
            raise ValueError("Unexpected webhook type")
        sim = value["metadata"]["phone_number_id"] == "sim"
        if not (value.get("messages") or value.get("statuses")):
            raise ValueError("Missing webhook content")
        for m in value.get("messages", []):
            if not m["id"]:
                raise ValueError("Empty message ID")
            number = m["from"].removeprefix("+")
            if not re.fullmatch("[1-9][0-9]{6,14}", number) or (sim and not FAKE.fullmatch(number)):
                raise ValueError("Invalid sender")
            digest = hmac.digest(pepper, f"+{number}".encode(), "sha256").hex()
            events.append(
                InboundMessage(
                    channel="fake" if sim else "whatsapp",
                    channel_message_id=m["id"],
                    received_at=received,
                    sent_at=m["timestamp"],
                    sender={
                        "phone_hash": digest,
                        "phone_enc": encrypt(number, digest)
                        if encrypt
                        and not sim
                        and not FAKE.fullmatch(number)
                        and m["type"] in ("audio", "text", "location", "interactive")
                        else None,
                    },
                    **_content(m),
                )
            )
        for s in value.get("statuses", []):
            events.append(
                EventEnvelope(
                    spec_version="1.0",
                    event_id=str(ULID()),
                    type="inbound.status",
                    occurred_at=s["timestamp"],
                    source="channel.whatsapp",
                    mode="real",
                    city_id=None,
                    correlation={},
                    actor={"type": "system"},
                    idempotency_key=f"wa:status:{s['id']}:{s['status']}",
                    payload={"channel_message_id": s["id"], "status": s["status"]},
                )
            )
    if not events:
        raise ValueError("Empty webhook")
    return events


def _meta(message: Rendered) -> dict:
    kind, p = message.kind, message.payload
    if kind == "template":
        return {"type": "template", "template": p}
    if kind == "text":
        return {"type": "text", "text": {"body": p["text"]}}
    if kind == "audio":
        return {"type": "audio", "audio": {"id": p["mediaKey"]}}
    if kind == "interactive_buttons":
        subtype = "button"
        action = {"buttons": [{"type": "reply", "reply": b} for b in p["buttons"]]}
    elif kind == "interactive_list":
        subtype = "list"
        action = {"button": p["button"], "sections": [{"rows": p["rows"]}]}
    elif kind == "location_request":
        subtype, action = "location_request_message", {"name": "send_location"}
    else:
        raise ValueError("Unsupported outbound kind")
    return {
        "type": "interactive",
        "interactive": {"type": subtype, "body": {"text": p["body"]}, "action": action},
    }


class EumSocialAdapter(ChannelAdapter):
    def __init__(
        self,
        client: BaseClient,
        phone_id: str,
        version: str,
        bucket: str,
        *,
        s3: BaseClient | None = None,
    ) -> None:
        self.client, self.phone_id, self.version, self.bucket = client, phone_id, version, bucket
        self.s3 = s3

    def _post(self, **payload: object) -> dict:
        return self.client.send_whatsapp_message(
            originationPhoneNumberId=self.phone_id,
            metaApiVersion=self.version,
            message=json.dumps(dict(messaging_product="whatsapp", **payload)).encode(),
        )

    def send(self, to: str, message: Rendered, case_ref: str | None = None) -> str:
        recipient = whatsapp_number(to)
        if message.kind == "audio" and message.payload.get("voice"):
            if not self.s3:
                raise ValueError("Expected outbound S3 client")
            url = self.s3.generate_presigned_url(
                "get_object",
                Params={"Bucket": self.bucket, "Key": message.payload["mediaKey"]},
                ExpiresIn=120,
            )
            media_id = self.client.post_whatsapp_message_media(
                originationPhoneNumberId=self.phone_id,
                sourceS3PresignedUrl={"url": url, "headers": {"Content-Type": "audio/ogg"}},
            )["mediaId"]
            return self._post(to=recipient, type="audio", audio={"id": media_id, "voice": True})[
                "messageId"
            ]
        return self._post(to=recipient, **_meta(message))["messageId"]

    def fetch_media(self, media_id: str, dest_key: str) -> str:
        if self.s3:
            url = self.s3.generate_presigned_url(
                "put_object", Params={"Bucket": self.bucket, "Key": dest_key}, ExpiresIn=120
            )
            self.client.get_whatsapp_message_media(
                mediaId=media_id,
                originationPhoneNumberId=self.phone_id,
                destinationS3PresignedUrl={"url": url, "headers": {}},
            )
            return dest_key
        self.client.get_whatsapp_message_media(
            mediaId=media_id,
            originationPhoneNumberId=self.phone_id,
            destinationS3File={"bucketName": self.bucket, "key": dest_key},
        )
        return dest_key + media_id  # EUM treats the supplied S3 key as a prefix.

    def mark_read(self, message_id: str) -> None:
        self._post(status="read", message_id=message_id)
