"""Shared DynamoDB Local world for the offer tests: one table per test, ULID ids, fake names."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from typing import Any
from uuid import uuid4

import pytest
from boto3.dynamodb.types import TypeDeserializer
from botocore.client import BaseClient
from ulid import ULID

from garmahat.adapters.dynamo import CaseRepository, encode
from garmahat.contracts.claim import Actor
from garmahat.services.case import stamp
from garmahat.services.offers import OfferService
from garmahat.testing.clock import FakeClock

VOLUNTEER = Actor(type="volunteer", id="x")


def make_table(ddb: BaseClient, indexes: tuple[str, ...] = ("GSI4",)) -> str:
    table = f"offers-{uuid4().hex}"

    def keys(prefix: str) -> list[dict]:
        return [
            {"AttributeName": f"{prefix}PK", "KeyType": "HASH"},
            {"AttributeName": f"{prefix}SK", "KeyType": "RANGE"},
        ]

    ddb.create_table(
        TableName=table,
        BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[
            {"AttributeName": f"{prefix}{suffix}", "AttributeType": "S"}
            for prefix in ("", *indexes)
            for suffix in ("PK", "SK")
        ],
        KeySchema=keys(""),
        GlobalSecondaryIndexes=[
            {
                "IndexName": index,
                "KeySchema": keys(index),
                "Projection": {"ProjectionType": "ALL"},
            }
            for index in indexes
        ],
    )
    return table


class World:
    """Builds items and reads them back. Phone numbers never appear here."""

    def __init__(self, svc: OfferService) -> None:
        self.svc, self.client, self.table, self.clock = svc, svc.client, svc.table, svc.clock

    def put(self, **item: Any) -> None:
        self.client.put_item(TableName=self.table, Item=encode(item))

    def get(self, pk: str, sk: str = "META") -> dict[str, Any]:
        row = self.client.get_item(
            TableName=self.table, Key=encode({"PK": pk, "SK": sk}), ConsistentRead=True
        )
        return {k: TypeDeserializer().deserialize(v) for k, v in row.get("Item", {}).items()}

    def case(self, state: str = "DISPATCHING", epoch: int = 1, **extra: Any) -> str:
        case_id = str(ULID())
        at = stamp(self.clock.now())
        item = {
            "PK": f"CASE#{case_id}", "SK": "META", "caseId": case_id, "cityId": "patna",
            "mode": "real", "shortRef": f"GM-{uuid4().int % 9000 + 1000}", "state": state,
            "queueRank": 2, "round": 1, "version": 1, "eventSeq": 1, "dispatchEpoch": epoch, "createdAt": at,
            "GSI1PK": "OPEN#patna", "GSI1SK": f"2#{at}",
        }  # fmt: skip
        self.put(**(item | extra))
        return case_id

    def volunteer(self, name: str = "Asha Test", **extra: Any) -> str:
        vid = str(ULID())
        fields = {"onDuty": True, "activeCount": 0, "maxActive": 1, "cityId": "patna"} | extra
        self.put(PK=f"VOL#{vid}", SK="META", volunteerId=vid, name=name, **fields)
        return vid

    def offer(
        self,
        case_id: str,
        vid: str,
        state: str = "PENDING",
        ttl: float = 600,
        epoch: int = 1,
        round_no: int = 1,
    ) -> str:
        now = self.clock.now()
        sk = f"OFFER#{epoch}#{round_no}#{vid}"
        extra = {"GSI4PK": f"VOLPENDING#{vid}", "GSI4SK": stamp(now + timedelta(seconds=ttl))}
        self.put(
            PK=f"CASE#{case_id}",
            SK=sk,
            caseId=case_id,
            volunteerId=vid,
            cityId="patna",
            shortRef="GM-1000",
            state=state,
            dispatchEpoch=epoch,
            round=round_no,
            rank=1,
            kind="auto",
            ranking={"travelTimeS": 300},
            sentAt=stamp(now),
            mode="real",
            expiresAt=stamp(now + timedelta(seconds=ttl)),
            **(extra if state == "PENDING" else {}),
        )
        return f"{case_id}.{epoch}.{round_no}.{vid}"

    def state(self, offer_id: str) -> str:
        case_id, epoch, round_no, vid = offer_id.split(".")
        return self.get(f"CASE#{case_id}", f"OFFER#{epoch}#{round_no}#{vid}")["state"]

    def rows(self, case_id: str, prefix: str) -> list[dict[str, Any]]:
        return self.svc._query(f"CASE#{case_id}", prefix)

    def volunteer_item(self, vid: str) -> dict[str, Any]:
        return self.get(f"VOL#{vid}")


def run_parallel(fns: list) -> list:
    """Release every callable at once from a barrier; return results (exceptions included)."""
    barrier = Barrier(len(fns))

    def go(fn: Any) -> Any:
        barrier.wait()
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - the tests inspect it
            return exc

    with ThreadPoolExecutor(len(fns)) as pool:
        return list(pool.map(go, fns))


@pytest.fixture
def world(ddb: BaseClient) -> Iterator[World]:
    table = make_table(ddb)
    try:
        yield World(OfferService(CaseRepository(ddb, table, FakeClock())))
    finally:
        ddb.delete_table(TableName=table)
