from uuid import uuid4

import pytest
from botocore.client import BaseClient


@pytest.mark.ddb
def test_round_trip(ddb: BaseClient) -> None:
    table = f"smoke-{uuid4().hex}"
    ddb.create_table(
        TableName=table,
        AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}],
        KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}],
        BillingMode="PAY_PER_REQUEST",
    )
    try:
        key = {"pk": {"S": "case-1"}}
        ddb.put_item(TableName=table, Item=key, ConditionExpression="attribute_not_exists(pk)")
        assert ddb.get_item(TableName=table, Key=key, ConsistentRead=True)["Item"] == key
    finally:
        ddb.delete_table(TableName=table)
