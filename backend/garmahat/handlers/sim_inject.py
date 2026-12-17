import hashlib
import json
import logging
import os
from typing import Any

import boto3
from botocore.client import BaseClient
from ulid import ULID

from garmahat.adapters.sim import build_inbound_event, sim_item
from garmahat.contracts.inbound_message import Interactive, Location

REPLIES = {
    "reporter": {"F", "L"},
    "volunteer": {"O", "Q", "S", "U", "I", "G", "K"},
    "shelter": {"H"},
    "caretaker": {"H"},
}


def _payload(role: str, data: dict) -> tuple[str, dict]:
    kind = data["kind"]
    if role not in REPLIES or not data["clientRequestId"]:
        raise ValueError("Invalid simulator request")
    if kind == "text" and 0 < len(data["text"]) <= 4096:
        return kind, {"text": data["text"]}
    if kind == "location":
        pin = Location(**data["location"], name=data.get("locationName"), source="whatsapp_pin")
        return kind, pin.model_dump(include={"name", "lat", "lng"})
    if (
        kind in ("audio", "image")
        and data["mimeType"].startswith(kind + "/")
        and data["mediaKey"].startswith(
            (f"sim-media/{data['phoneId']}/", f"sim/{data['phoneId']}/")
        )
        and ".." not in data["mediaKey"].split("/")
    ):
        return kind, {"mediaKey": data["mediaKey"]}
    if kind in ("interactive", "button_reply", "list_reply"):
        choice = Interactive(id=data["interactiveId"], title=data.get("interactiveTitle"))
        prefix, sep, _ = choice.id.partition("|")
        if sep and prefix in REPLIES[role]:
            return "interactive", choice.model_dump(exclude_none=True)
    raise ValueError("Invalid input for simulated phone")


def inject(data: dict, table: Any, sns: BaseClient, topic: str) -> dict:
    pk = "SIMPHONE#" + data["phoneId"]
    phone = table.get_item(Key={"PK": pk, "SK": "META"}, ConsistentRead=True).get("Item")
    if not phone:
        raise ValueError("Unknown simulated phone")
    kind, payload = _payload(phone["role"], data)
    uid = ULID()
    if kind == "image":
        media_key = payload["mediaKey"]
        if media_key.startswith("sim-media/"):
            boto3.client("s3").delete_object(Bucket=os.environ["SIM_MEDIA_BUCKET"], Key=media_key)
        logging.getLogger(__name__).info("media.image_discarded messageId=%s", uid)
        return {
            "phoneId": data["phoneId"],
            "id": str(uid),
            "direction": "in",
            "kind": kind,
            "at": uid.datetime.isoformat(),
            "payload": {},
        }
    event = build_inbound_event(phone, data, uid=uid)
    item = sim_item(data["phoneId"], uid, "in", kind, payload)
    key = {"PK": pk, "SK": "REQUEST#" + data["clientRequestId"]}
    digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    receipt = dict(**key, uid=str(uid), digest=digest, ttl=item["ttl"])
    # Reserve the request and its thread entry together. A publish retry reuses the wamid.
    client = table.meta.client
    try:
        client.transact_write_items(
            TransactItems=[
                {
                    "Put": {
                        "TableName": table.name,
                        "Item": row,
                        "ConditionExpression": "attribute_not_exists(PK)",
                    }
                }
                for row in (receipt, item)
            ]
        )
    except client.exceptions.TransactionCanceledException:
        receipt = table.get_item(Key=key, ConsistentRead=True).get("Item")
        if not receipt:
            raise
        if receipt["digest"] != digest:
            raise ValueError("Conflicting clientRequestId") from None
        uid = ULID.from_str(receipt["uid"])
        item = sim_item(data["phoneId"], uid, "in", kind, payload)
        event = build_inbound_event(phone, data, uid=uid)
    if not receipt.get("published"):
        sns.publish(TopicArn=topic, Message=json.dumps(event))
        table.update_item(
            Key=key,
            ConditionExpression="uid = :id",
            UpdateExpression="SET published = :yes",
            ExpressionAttributeValues={":id": str(uid), ":yes": True},
        )
    result = {k: item[k] for k in ("phoneId", "id", "direction", "kind", "at")}
    # AWSJSON: hand AppSync an object, or it encodes the stored JSON string a second time.
    stored = item["payload"]
    result["payload"] = json.loads(stored) if isinstance(stored, str) else stored
    return result


def handler(event: dict, context: object) -> dict:
    table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
    try:
        return inject(
            event["arguments"]["input"], table, boto3.client("sns"), os.environ["INBOUND_TOPIC_ARN"]
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValueError("Invalid simSend request") from None
