"""Publish simulator stream inserts to AppSync using the Lambda IAM role."""

import json
import os
from typing import Any
from urllib.request import Request, urlopen

from boto3.dynamodb.types import TypeDeserializer
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.session import get_session

MUTATION = """
mutation PublishSimMessage($input: SimMessageInput!) {
  publishSimMessage(input: $input) { phoneId id direction kind payload at }
}
"""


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


def _publish(message: dict[str, Any]) -> None:
    body = json.dumps({"query": MUTATION, "variables": {"input": message}}).encode()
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
    if result.get("errors") or not (result.get("data") or {}).get("publishSimMessage"):
        raise RuntimeError("Simulator publish failed")


def handler(event: dict[str, Any], _context: object) -> dict[str, list[dict[str, str]]]:
    for record in event["Records"]:
        try:
            message = _message(record)
            if message is not None:
                _publish(message)
        except Exception:  # noqa: BLE001
            # Lambda checkpoints at the first failed sequence number. Stop here
            # so successful publishes after this record are not replayed.
            return {"batchItemFailures": [{"itemIdentifier": record["dynamodb"]["SequenceNumber"]}]}
    return {"batchItemFailures": []}
