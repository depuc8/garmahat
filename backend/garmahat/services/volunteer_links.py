"""One-time volunteer sign-in links: issue (coordinator) and redeem (Cognito CUSTOM_AUTH).

Only sha256(token) is ever stored (`AUTH#<hash>`); the token itself and any phone number
stay out of items, logs and return values other than the link handed to the coordinator.
"""

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta

from boto3.dynamodb.types import TypeDeserializer
from botocore.client import BaseClient
from botocore.exceptions import ClientError
from ulid import ULID

from garmahat.adapters.dynamo import encode
from garmahat.testing.clock import Clock

LINK_TTL = timedelta(minutes=15)
AUDIT_TTL = timedelta(days=365)
GROUP = "volunteer"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _decode(item: dict) -> dict:
    return {k: TypeDeserializer().deserialize(v) for k, v in item.items()}


def _cities(identity: dict, default: str) -> set[str]:
    claim = (identity.get("claims") or {}).get("custom:cities", default)
    values = claim if isinstance(claim, list) else str(claim).split(",")
    return {c.strip() for c in values if c.strip()}


def _is_admin(identity: dict) -> bool:
    groups = identity.get("groups") or (identity.get("claims") or {}).get("cognito:groups") or []
    return "admin" in (groups if isinstance(groups, list) else [groups])


def issue_link(
    event: dict,
    *,
    ddb: BaseClient,
    cognito: BaseClient,
    clock: Clock,
    table: str,
    pool_id: str,
    base_url: str,
    default_cities: str = "",
) -> dict:
    """Create a single-use link for a volunteer in the caller's city."""
    identity = event.get("identity") or {}
    actor = identity.get("username") or identity.get("sub")
    volunteer_id = event["arguments"]["volunteerId"]
    if not actor:
        raise ValueError("Not signed in")
    row = ddb.get_item(
        TableName=table,
        Key=encode({"PK": f"VOL#{volunteer_id}", "SK": "META"}),
        ConsistentRead=True,
    ).get("Item")
    volunteer = _decode(row) if row else {}
    # One message for "missing" and "other city", so ids in other cities are not probeable.
    if not volunteer or not (
        _is_admin(identity) or volunteer.get("cityId") in _cities(identity, default_cities)
    ):
        raise ValueError("Volunteer not found")

    user = {"UserPoolId": pool_id, "Username": volunteer_id}
    try:
        cognito.admin_create_user(**user, MessageAction="SUPPRESS")
        # A permanent random password nobody knows moves the user out of FORCE_CHANGE_PASSWORD
        # so CUSTOM_AUTH works. The client has no password flow, so it can never be used.
        cognito.admin_set_user_password(**user, Password=_random_password(), Permanent=True)
    except ClientError as error:
        if error.response["Error"]["Code"] != "UsernameExistsException":
            raise
    cognito.admin_add_user_to_group(**user, GroupName=GROUP)  # idempotent

    now = clock.now()
    expires = now + LINK_TTL
    token = secrets.token_urlsafe(32)
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    link = {
        "PK": f"AUTH#{token_hash(token)}",
        "SK": "META",
        "volunteerId": volunteer_id,
        "expiresAt": expires.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ttl": int(expires.timestamp()),
    }
    audit = {
        "PK": f"AUDIT#{now:%Y-%m-%d}",
        "SK": f"{stamp}#{ULID()}",
        "actor": actor,
        "action": "issueVolunteerLink",
        "target": f"VOL#{volunteer_id}",
        "cityId": volunteer.get("cityId"),
        "at": stamp,
        "ttl": int((now + AUDIT_TTL).timestamp()),
    }
    # Both items or neither: a link is never usable without its audit trail.
    ddb.transact_write_items(
        TransactItems=[
            {
                "Put": {
                    "TableName": table,
                    "Item": encode(item),
                    "ConditionExpression": "attribute_not_exists(PK)",
                }
            }
            for item in (link, audit)
        ]
    )
    return {
        "volunteerId": volunteer_id,
        "url": f"{base_url}#u={volunteer_id}&t={token}",
        "expiresAt": link["expiresAt"],
    }


def _random_password() -> str:
    # Satisfies the default pool policy (upper, lower, digit, symbol).
    return "Aa1!" + secrets.token_urlsafe(32)


def redeem(answer: str, username: str, *, ddb: BaseClient, table: str, now: datetime) -> bool:
    """Check the answer against the stored hash and consume it. True only the first time."""
    digest = token_hash(answer)
    key = encode({"PK": f"AUTH#{digest}", "SK": "META"})
    item = ddb.get_item(TableName=table, Key=key, ConsistentRead=True).get("Item")
    if not item:
        return False
    stored = _decode(item)
    # The key already matched by lookup; compare again in constant time and bind to the user.
    if not hmac.compare_digest(stored["PK"], f"AUTH#{digest}") or not hmac.compare_digest(
        str(stored.get("volunteerId", "")), username
    ):
        return False
    try:
        # Single use, and an item that TTL has not removed yet still counts as expired.
        ddb.delete_item(
            TableName=table,
            Key=key,
            ConditionExpression="attribute_exists(PK) AND volunteerId = :v AND #ttl > :now",
            ExpressionAttributeNames={"#ttl": "ttl"},
            ExpressionAttributeValues=encode({":v": username, ":now": int(now.timestamp())}),
        )
    except ClientError as error:
        if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise
    return True
