"""Publish simulator messages and dashboard case and entity changes to AppSync (IAM role)."""

import json
import os
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from urllib.request import Request, urlopen

from boto3.dynamodb.types import TypeDeserializer
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.session import get_session

MUTATIONS = {
    "publishSimMessage": """
mutation PublishSimMessage($input: SimMessageInput!) {
  publishSimMessage(input: $input) { phoneId id direction kind payload at }
}
""",
    "publishCaseChange": """
mutation PublishCaseChange($input: CaseChangeInput!) {
  publishCaseChange(input: $input) { cityId mode caseId version removed summary }
}
""",
    "publishEntityChange": """
mutation PublishEntityChange($input: EntityChangeInput!) {
  publishEntityChange(input: $input) { cityId mode entity id version data }
}
""",
}
LEVELS = ("CRITICAL", "HIGH", "MEDIUM", "LOW")
STALE_POSITION_S = 20 * 60  # PLAN: stale position after 20 minutes
FRESH_BEDS_S = 4 * 3600  # PLAN: bed counts are fresh for 4 hours


def _plain(image: dict[str, Any]) -> dict[str, Any]:
    deserializer = TypeDeserializer()
    return {key: deserializer.deserialize(value) for key, value in image.items()}


def _number(value: object) -> int | float:
    # DynamoDB Numbers deserialize to Decimal. AppSync expects JSON numbers.
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    raise TypeError(type(value).__name__)


def _json(value: object) -> str:
    return json.dumps(value, default=_number)


def _point(place: object) -> dict[str, Any] | None:
    if isinstance(place, dict) and "lat" in place and "lng" in place:
        return {"lat": _number(place["lat"]), "lng": _number(place["lng"])}
    return None


def _quantities(items: object) -> list[dict[str, Any]]:
    return [{"item": k, "quantity": _number(v)} for k, v in (items or {}).items()]  # type: ignore[attr-defined]


def _age_s(now: datetime, stamp: object) -> float | None:
    return (now - datetime.fromisoformat(stamp)).total_seconds() if isinstance(stamp, str) else None


def _case_change(record: dict[str, Any]) -> dict[str, Any] | None:
    """CaseChangeInput for a case META record. Carries IDs, status and the CaseSummary fields."""
    change = record["dynamodb"]
    removed = record["eventName"] == "REMOVE"
    image = change.get("OldImage" if removed else "NewImage")
    if not image:
        return None
    item = _plain(image)
    city = item.get("cityId")
    if not city:
        return None  # Dashboard subscriptions are per city; the case has no location yet.
    place = item.get("location") or {}
    rank = int(item.get("queueRank", 2))
    summary = {
        "id": item["caseId"],
        "shortRef": item["shortRef"],
        "state": item["state"],
        "urgencyLevel": item.get("urgencyLevel") or LEVELS[rank - 1],
        "urgencyScore": item.get("urgencyScore", 0),
        "medicalFlag": item.get("medicalFlag", False),
        "point": _point(place.get("point")),
        "peopleSummary": item.get("peopleSummary") or item.get("summaryEn"),
        "createdAt": item["createdAt"],
        "escalated": item["state"] == "ESCALATED",
        "assignedVolunteerName": item.get("assignedVolunteerName"),
        "flags": item.get("flags", []),
    }
    return {
        "cityId": city,
        "mode": str(item.get("mode", "real")).upper(),
        "caseId": item["caseId"],
        "version": int(item.get("version", 1)),
        "removed": removed,
        "summary": _json(summary),
    }


def _volunteer(item: dict[str, Any], now: datetime) -> dict[str, Any]:
    """Volunteer fields only: no phone, hash or party reference."""
    age = _age_s(now, item.get("lastPosAt"))
    if not item.get("active") or not item.get("onDuty"):
        status = "OFF_DUTY"
    elif item.get("activeCaseId") or item.get("activeCount", 0) > 0:
        status = "BUSY"
    elif age is None or age > STALE_POSITION_S:
        status = "STALE"
    else:
        status = "FREE"
    channel = {"web": "WEB", "both": "BOTH"}.get(item.get("channel", ""), "WHATSAPP")
    source = item.get("positionSource")
    return {
        "id": item["volunteerId"],
        "name": item["name"],
        "zones": item.get("zones", []),
        "travelMode": str(item.get("travelMode", "WALKING")).upper(),
        "languages": item.get("languages", []),
        "vettingStatus": item.get("vettingStatus", "unknown"),
        "optIn": item.get("optIn", False),
        "drillOptIn": item.get("drillOptIn", False),
        "active": item.get("active", False),
        "onDuty": item.get("onDuty", False),
        "status": status,
        "channel": channel,
        "position": _point(item.get("lastPos")),
        "positionSource": source.upper() if source else None,
        "positionAt": item.get("lastPosAt"),
        "bag": _quantities(item.get("bag")),
        "activeCaseId": item.get("activeCaseId"),
        "assignmentsTonight": item.get("assignmentsTonight", 0),
    }


def _shelter(item: dict[str, Any], now: datetime) -> dict[str, Any] | None:
    point = _point(item.get("location"))
    if point is None:
        return None
    age = _age_s(now, item.get("bedsUpdatedAt"))
    return {
        "id": item["id"],
        "name": item["name"],
        "type": str(item.get("type", "MIXED")).upper(),
        "point": point,
        "capacity": item.get("capacity", 0),
        "freeBeds": item.get("freeBeds"),
        "bedsUpdatedAt": item.get("bedsUpdatedAt"),
        "fresh": age is not None and age <= FRESH_BEDS_S,
        "openingHours": item.get("openingHours"),
        "active": item.get("active", False),
    }


def _entity_change(record: dict[str, Any], now: datetime) -> dict[str, Any] | None:
    change = record["dynamodb"]
    if record["eventName"] == "REMOVE" or not change.get("NewImage"):
        return None
    item = _plain(change["NewImage"])
    kind = change["Keys"]["PK"]["S"].split("#", 1)[0]
    data = _volunteer(item, now) if kind == "VOL" else _shelter(item, now)
    if data is None or not item.get("cityId"):
        return None
    return {
        "cityId": item["cityId"],
        "mode": "REAL",
        "entity": "VOLUNTEER" if kind == "VOL" else "SHELTER",
        "id": data["id"],
        "version": int(item.get("version", 1)),
        "data": _json(data),
    }


def _message(record: dict[str, Any]) -> dict[str, Any] | None:
    if record["eventName"] != "INSERT":
        return None
    change = record["dynamodb"]
    pk = change["Keys"]["PK"]["S"]
    sk = change["Keys"]["SK"]["S"]
    if not pk.startswith("SIMPHONE#") or not sk.startswith("MSG#"):
        return None
    _, at, message_id = sk.split("#", 2)
    image = change["NewImage"]
    payload = image["payload"]
    if "S" in payload:
        payload_json = payload["S"]
    else:
        # DynamoDB Numbers deserialize to Decimal. AppSync expects JSON numbers.
        payload_json = json.dumps(TypeDeserializer().deserialize(payload), default=float)
    return {
        "phoneId": pk.removeprefix("SIMPHONE#"),
        "id": image.get("id", {}).get("S", message_id),
        "direction": image["direction"]["S"],
        "kind": image["kind"]["S"],
        "payload": payload_json,
        "at": image.get("at", {}).get("S", at),
    }


def _publish(mutation: str, message: dict[str, Any]) -> None:
    body = json.dumps({"query": MUTATIONS[mutation], "variables": {"input": message}}).encode()
    endpoint = os.environ["APPSYNC_URL"]
    headers = {"Content-Type": "application/json"}
    request = AWSRequest(method="POST", url=endpoint, data=body, headers=headers)
    credentials = get_session().get_credentials()
    if credentials is None:
        raise RuntimeError("Missing publisher credentials")
    SigV4Auth(credentials.get_frozen_credentials(), "appsync", os.environ["AWS_REGION"]).add_auth(
        request
    )
    with urlopen(
        Request(endpoint, data=body, headers=dict(request.headers)), timeout=2
    ) as response:
        result = json.load(response)
    if result.get("errors") or not (result.get("data") or {}).get(mutation):
        raise RuntimeError("Realtime publish failed")


def _now() -> datetime:
    return datetime.now(UTC)


def _route(record: dict[str, Any], now: datetime) -> tuple[str, dict[str, Any] | None]:
    keys = record["dynamodb"].get("Keys", {})
    pk, sk = keys.get("PK", {}).get("S", ""), keys.get("SK", {}).get("S", "")
    if pk.startswith("CASE#") and sk == "META":
        return "publishCaseChange", _case_change(record)
    if pk.startswith(("VOL#", "SHELTER#")) and sk == "META":
        return "publishEntityChange", _entity_change(record, now)
    return "publishSimMessage", _message(record)


def handler(event: dict[str, Any], _context: object) -> dict[str, list[dict[str, str]]]:
    for record in event["Records"]:
        try:
            mutation, message = _route(record, _now())
            if message is not None:
                _publish(mutation, message)
        except Exception:  # noqa: BLE001
            # Lambda checkpoints at the first failed sequence number. Stop here
            # so successful publishes after this record are not replayed.
            return {"batchItemFailures": [{"itemIdentifier": record["dynamodb"]["SequenceNumber"]}]}
    return {"batchItemFailures": []}
