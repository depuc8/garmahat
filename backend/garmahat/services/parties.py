import hmac
import re
from typing import Any

from garmahat.adapters.channel import PartyRef
from garmahat.adapters.dynamo import CaseRepository, encode
from garmahat.adapters.eum_social import FAKE
from garmahat.contracts import InboundMessage
from garmahat.services.case import stamp


def language(text: str, previous: str) -> str:
    if re.search(r"[\u0900-\u097f]", text):
        return "hi-Deva"
    if re.search(
        r"\b(hai|hain|madad|chahiye|kambal|thand|sardi|bachcha|aadmi|buzurg|behosh|"
        r"nahi|nhi|raha|rahi|rahe|paas|yahan|ek|dusra|koi|kya|karo|saans|bacha)\b",
        text.casefold(),
    ):
        return "hi-Latn"
    return "en" if re.search("[a-zA-Z]", text) else previous


def _sim_phone(table: Any, digest: str, pepper: bytes) -> dict:
    # The EUM parser retains only the HMAC. Use the same directory as simPhones.
    query = {
        "KeyConditionExpression": "PK = :pk AND begins_with(SK, :prefix)",
        "ExpressionAttributeValues": {":pk": "SIMPHONES", ":prefix": "PHONE#"},
        "ConsistentRead": True,
    }
    while True:
        page = table.query(**query)
        for entry in page["Items"]:
            number = entry["number"].replace(" ", "").removeprefix("+")
            if not FAKE.fullmatch(number):
                continue
            if hmac.digest(pepper, f"+{number}".encode(), "sha256").hex() == digest:
                key = {"PK": "SIMPHONE#" + entry["SK"][6:], "SK": "META"}
                phone = table.get_item(Key=key, ConsistentRead=True)["Item"]
                if phone["number"].replace(" ", "").removeprefix("+") == number:
                    return phone
                raise ValueError("Stale simulated phone")
        if "LastEvaluatedKey" not in page:
            raise ValueError("Unknown simulated phone")
        query["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def resolve(
    table: Any, repo: CaseRepository, message: InboundMessage, pepper: bytes
) -> tuple[PartyRef, dict]:
    digest = message.sender.phone_hash
    if not digest:
        raise ValueError("Missing sender hash")
    sim = message.channel == "fake"
    if sim:
        row = _sim_phone(table, digest, pepper)
        pk = row["PK"]
    else:
        pk = f"PARTY#{digest}"
        row = table.get_item(Key={"PK": pk, "SK": "META"}, ConsistentRead=True).get("Item", {})
    lang = language(message.text or "", row.get("language", "en"))
    party = PartyRef(
        pk.split("#", 1)[1],
        row.get("role", "reporter"),
        "sim" if sim else "whatsapp",
        lang,
        message.received_at,
    )
    values = {":lang": lang, ":at": stamp(message.received_at)}
    lang_value = ":lang" if message.text else "if_not_exists(#lang, :lang)"
    update = f"SET #lang = {lang_value}, lastMessageAt = :at"
    if not sim:
        update += ", phoneHash = :hash, #role = if_not_exists(#role, :role)"
        values.update({":hash": digest, ":role": party.role})
        if message.sender.phone_enc:
            update += ", phoneEnc = if_not_exists(phoneEnc, :enc)"
            values[":enc"] = message.sender.phone_enc
    write = {
        "TableName": repo.table,
        "Key": encode({"PK": pk, "SK": "META"}),
        "UpdateExpression": update,
        "ExpressionAttributeNames": {"#lang": "language", **({} if sim else {"#role": "role"})},
        "ExpressionAttributeValues": encode(values),
    }
    if sim:
        write["ConditionExpression"] = "attribute_exists(PK)"
    return party, {"Update": write}
