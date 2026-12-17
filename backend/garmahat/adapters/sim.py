import json
from typing import Any

from botocore.client import BaseClient
from ulid import ULID

from .channel import ChannelAdapter, Rendered
from .eum_social import FAKE


def build_inbound_event(phone: dict, input: dict, *, uid: ULID | None = None) -> dict:
    uid = uid or ULID()
    number = phone["number"].replace(" ", "").removeprefix("+")
    if not FAKE.fullmatch(number):
        raise ValueError("Expected simulated phone")
    kind = input["kind"]
    message = {
        "id": f"wamid.SIM.{uid}",
        "from": number,
        "timestamp": str(int(uid.timestamp)),
        "type": kind,
    }
    if kind == "text":
        message[kind] = {"body": input["text"]}
    elif kind == "location":
        loc = input["location"]
        message[kind] = {
            "latitude": loc["lat"],
            "longitude": loc["lng"],
            "name": input.get("locationName"),
        }
    elif kind in ("audio", "image"):
        message[kind] = {
            "id": "sim-" + input["mediaKey"],
            "mime_type": input["mimeType"],
            "voice": kind == "audio",
        }
    elif kind in ("interactive", "button_reply", "list_reply"):
        choice = input["interactiveId"]
        if kind == "interactive":
            kind = "list_reply" if choice.startswith(("U|", "Q|", "I|")) else "button_reply"
        message["type"] = "interactive"
        message["interactive"] = {
            "type": kind,
            kind: {"id": choice, "title": input.get("interactiveTitle")},
        }
        if input.get("contextMessageId"):
            message["context"] = {"id": input["contextMessageId"]}
    else:
        raise ValueError("Unsupported simulator input")
    value = {
        "messaging_product": "whatsapp",
        "metadata": {"phone_number_id": "sim"},
        "messages": [message],
    }
    return {
        "message_timestamp": uid.datetime.isoformat(),
        "messageId": str(uid),
        "whatsAppWebhookEntry": json.dumps(
            {"id": "sim", "changes": [{"field": "messages", "value": value}]}
        ),
    }


def sim_item(
    phone_id: str, uid: ULID, direction: str, kind: str, payload: dict, case_ref: str | None = None
) -> dict:
    at = uid.datetime.isoformat(timespec="milliseconds")
    return {
        "PK": f"SIMPHONE#{phone_id}",
        "SK": f"MSG#{at}#{uid}",
        "phoneId": phone_id,
        "id": str(uid),
        "direction": direction,
        "kind": kind,
        "payload": json.dumps(payload),
        "at": at,
        "caseRef": case_ref,
        "status": "received" if direction == "in" else "sent",
        "ttl": int(uid.timestamp) + 7 * 86400,
    }


class SimAdapter(ChannelAdapter):
    def __init__(
        self, table: Any, s3: BaseClient | None = None, sim_bucket: str = "", bucket: str = ""
    ) -> None:
        self.table, self.s3, self.sim_bucket, self.bucket = table, s3, sim_bucket, bucket

    def send(self, to: str, message: Rendered, case_ref: str | None = None) -> str:
        item = sim_item(to, ULID(), "out", message.kind, message.payload, case_ref)
        self.table.put_item(Item=item, ConditionExpression="attribute_not_exists(PK)")
        return item["id"]

    def fetch_media(self, media_id: str, dest_key: str) -> str:
        if not media_id.startswith("sim-") or not media_id[4:] or not self.s3:
            raise ValueError("Expected simulated media and S3 client")
        self.s3.copy_object(
            CopySource={"Bucket": self.sim_bucket, "Key": media_id[4:]},
            Bucket=self.bucket,
            Key=dest_key,
        )
        return dest_key

    def mark_read(self, message_id: str) -> None:
        # Injection already displays the incoming message on the simulated phone.
        pass
