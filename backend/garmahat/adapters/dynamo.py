"""Conditional case writes using an injected low-level DynamoDB client."""

from collections.abc import Iterator
from random import uniform
from uuid import uuid4

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.client import BaseClient

from garmahat.domain.entities import Case
from garmahat.testing.clock import Clock


class ConditionFailed(Exception):
    """The transaction item at the given index failed its precondition."""


def encode(fields: dict) -> dict:
    return {k: TypeSerializer().serialize(v) for k, v in fields.items()}


class CaseRepository:
    def __init__(self, client: BaseClient, table: str, clock: Clock) -> None:
        self.client, self.table, self.clock = client, table, clock

    def read(self, case_id: str, sk: str = "META") -> dict:
        return self.read_item(f"CASE#{case_id}", sk)

    def read_item(self, pk: str, sk: str = "META") -> dict:
        key = encode({"PK": pk, "SK": sk})
        row = self.client.get_item(TableName=self.table, Key=key, ConsistentRead=True)
        return {k: TypeDeserializer().deserialize(v) for k, v in row.get("Item", {}).items()}

    def query(self, pk: str, prefix: str, *, index: str | None = None) -> Iterator[dict]:
        keys = index or ""
        condition = f"{keys}PK = :pk"
        values = {":pk": pk}
        if prefix:
            condition += f" AND begins_with({keys}SK, :sk)"
            values[":sk"] = prefix
        pages = self.client.get_paginator("query").paginate(
            TableName=self.table,
            KeyConditionExpression=condition,
            ExpressionAttributeValues=encode(values),
            **({"IndexName": index} if index else {"ConsistentRead": True}),
        )
        decoder = TypeDeserializer()
        for page in pages:
            for row in page["Items"]:
                yield {k: decoder.deserialize(v) for k, v in row.items()}

    def get(self, case_id: str) -> Case:
        return Case.model_validate(self.read(case_id))

    def next_ref(self) -> str:
        result = self.client.update_item(
            TableName=self.table,
            Key=encode({"PK": "COUNTER#caseRef", "SK": "META"}),
            UpdateExpression="ADD seq :one",
            ExpressionAttributeValues=encode({":one": 1}),
            ReturnValues="UPDATED_NEW",
        )
        return f"GM-{int(result['Attributes']['seq']['N']):04d}"

    def put(self, pk: str, sk: str = "META", **fields: object) -> dict:
        item = encode(dict(PK=pk, SK=sk, **fields))
        return {
            "Put": {
                "TableName": self.table,
                "Item": item,
                "ConditionExpression": "attribute_not_exists(PK)",
            }
        }

    def update(
        self,
        case: Case,
        changes: dict,
        guard: str = "",
        *,
        bump_event_seq: bool = True,
        **params: object,
    ) -> dict:
        names = {"#state": "state", **{f"#{key}": key for key in changes}}
        values = {f":{k}": v for k, v in changes.items() if v is not None}
        values.update({":old": case.state, ":v": case.version, ":one": 1, **params})
        sets = [f"#{k} = :{k}" for k, v in changes.items() if v is not None]
        remove = [f"#{k}" for k, v in changes.items() if v is None]
        expression = "SET " + ", ".join(sets)
        if remove:
            expression += " REMOVE " + ", ".join(remove)
        expression += " ADD version :one"
        if bump_event_seq:
            expression += ", eventSeq :one"
        return {
            "Update": {
                "TableName": self.table,
                "Key": encode({"PK": f"CASE#{case.case_id}", "SK": "META"}),
                "ConditionExpression": "#state = :old AND version = :v" + guard,
                "UpdateExpression": expression,
                "ExpressionAttributeNames": names,
                "ExpressionAttributeValues": encode(values),
            }
        }

    def commit(self, *writes: dict) -> None:
        token = uuid4().hex
        for write in writes:
            next(iter(write.values()))["ReturnValuesOnConditionCheckFailure"] = "ALL_OLD"
        for attempt in range(4):
            try:
                self.client.transact_write_items(
                    TransactItems=list(writes), ClientRequestToken=token
                )
                return
            except self.client.exceptions.TransactionCanceledException as exc:
                codes = [r["Code"] for r in exc.response.get("CancellationReasons", [])]
                if "ConditionalCheckFailed" in codes:
                    raise ConditionFailed(codes.index("ConditionalCheckFailed")) from exc
                if attempt == 3 or "TransactionConflict" not in codes:
                    raise
                self.clock.sleep(uniform(0.02, 0.08))
