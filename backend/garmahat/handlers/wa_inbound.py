import hashlib
import os
from base64 import b64encode
from functools import cache
from typing import Any

import boto3

from garmahat.adapters.delivery import deliver_once
from garmahat.adapters.dynamo import CaseRepository
from garmahat.adapters.eum_social import parse
from garmahat.contracts.inbound_message import InboundMessage
from garmahat.handlers import volunteer
from garmahat.services import intake
from garmahat.services.conversations import Conversations
from garmahat.testing.clock import SystemClock


def _key(message: InboundMessage) -> str:
    if reply := message.interactive:
        identity = reply.id + (reply.context_message_id or "") + (message.sender.phone_hash or "")
        return "wa:btn:" + hashlib.sha256(identity.encode()).hexdigest()
    return "wa:" + message.channel_message_id


@cache
def _resources() -> tuple[Any, bytes, CaseRepository]:
    secret = boto3.client("secretsmanager").get_secret_value(SecretId=os.environ["PEPPER_ARN"])
    table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
    repo = CaseRepository(boto3.client("dynamodb"), table.name, SystemClock())
    return table, secret["SecretString"].encode(), repo


def encrypt_contact(number: str, digest: str) -> str | None:
    _, _, repo = _resources()
    if repo.read_item(f"PARTY#{digest}").get("phoneEnc"):
        return None
    result = boto3.client("kms").encrypt(
        KeyId=os.environ["NOTICE_PII_KEY_ARN"],
        Plaintext=number.encode(),
        EncryptionContext={"purpose": "messaging", "partyId": digest},
    )
    return b64encode(result["CiphertextBlob"]).decode()


def handler(event: dict, context: object) -> dict:
    table, pepper, repo = _resources()

    def route(message: InboundMessage) -> str | None:
        if message.interactive and message.interactive.id.startswith(("O|", "Q|", "S|", "U|")):
            volunteer.button(Conversations(repo, table), message, pepper, _key(message))
            return None
        return intake.handle(message, table=table, repo=repo, pepper=pepper)

    failed = []
    for record in event["Records"]:
        try:
            for message in parse(record, pepper, encrypt_contact):
                if isinstance(message, InboundMessage):
                    if message.kind == "image":
                        intake.handle(message, table=table, repo=repo, pepper=pepper)
                        continue
                    deliver_once(
                        table,
                        "INMSG#" + _key(message),
                        lambda m=message: route(m),
                    )
                # Delivery status notifications are never conversations.
        except Exception:  # noqa: BLE001 - isolate SQS records, including intake failures
            # Validation and SDK exceptions can include the entire webhook.
            failed.append({"itemIdentifier": record["messageId"]})
    return {"batchItemFailures": failed}
