"""Conditional channel receipts. Fence late completions with the owning lease ID."""

from collections.abc import Callable
from time import time
from typing import Any

from ulid import ULID


def deliver_once(table: Any, pk: str, deliver: Callable[[], str | None]) -> str | None:
    outbound = pk.startswith("OUTMSG#")
    active, done = ("SENDING", "SENT") if outbound else ("IN_PROGRESS", "COMPLETED")
    key = {"PK": pk, "SK": "META"}
    now, owner = int(time()), str(ULID())
    names = {"#s": "status"}
    guard = "attribute_not_exists(PK) OR (#s = :active AND leaseUntil < :now)"
    values = {":active": active, ":now": now}
    if outbound:
        guard += " OR #s = :retry"
        values[":retry"] = "FAILED_RETRYABLE"
    try:
        table.put_item(
            Item=dict(
                **key, status=active, leaseUntil=now + 60, leaseId=owner, ttl=now + 7 * 86400
            ),
            ConditionExpression=guard,
            ExpressionAttributeNames=names,
            ExpressionAttributeValues=values,
        )
    except table.meta.client.exceptions.ConditionalCheckFailedException:
        row = table.get_item(Key=key, ConsistentRead=True)["Item"]
        if row["status"] == done:
            return row.get("messageId" if outbound else "result")
        raise RuntimeError("Delivery in progress") from None

    def finish(status: str, result: str | None) -> None:
        table.update_item(
            Key=key,
            ConditionExpression="leaseId = :owner AND #s = :active",
            UpdateExpression="SET #s = :status, #r = :result",
            ExpressionAttributeNames={**names, "#r": "messageId" if outbound else "result"},
            ExpressionAttributeValues={
                ":owner": owner,
                ":active": active,
                ":status": status,
                ":result": result,
            },
        )

    try:
        result = deliver()
    except Exception:
        if outbound:
            finish("FAILED_RETRYABLE", None)
        raise
    finish(done, result)
    return result
