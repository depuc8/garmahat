import json
from collections.abc import Iterator
from typing import Any
from unittest.mock import Mock
from uuid import uuid4

import boto3
import pytest
from botocore.client import BaseClient
from botocore.config import Config

from garmahat.adapters import delivery
from garmahat.adapters.channel import OutboundMessage, PartyRef
from garmahat.adapters.fake import FakeAdapter
from garmahat.adapters.sim import SimAdapter, build_inbound_event
from garmahat.handlers import sim_inject, wa_inbound
from garmahat.services import messenger

pytestmark = pytest.mark.ddb
PHONE = {"PK": "SIMPHONE#p", "SK": "META", "role": "reporter", "number": "+91 00000 00001"}
PARTY = PartyRef("p", "reporter", "sim")


@pytest.fixture
def table(ddb: BaseClient, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    monkeypatch.setenv("AWS_CONFIG_FILE", "/dev/null")
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", "/dev/null")
    resource = boto3.Session().resource(
        "dynamodb",
        endpoint_url=ddb.meta.endpoint_url,
        region_name="ap-south-1",
        aws_access_key_id="local",
        aws_secret_access_key="local",
        config=Config(proxies={}),
    )
    table = resource.create_table(
        TableName="channel-" + uuid4().hex,
        BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[{"AttributeName": k, "AttributeType": "S"} for k in ("PK", "SK")],
        KeySchema=[
            {"AttributeName": "PK", "KeyType": "HASH"},
            {"AttributeName": "SK", "KeyType": "RANGE"},
        ],
    )
    try:
        yield table
    finally:
        table.delete()


def test_outmsg(table: Any) -> None:
    msg = OutboundMessage(PARTY, "reporter.eta", "ack", {"minutes": "7"}, case_ref="GM-1")
    adapters = {"sim": SimAdapter(table)}
    mid = messenger.send(msg, table, adapters)
    assert messenger.send(msg, table, adapters) == mid
    rows = table.scan(ConsistentRead=True)["Items"]
    [item] = [r for r in rows if r["PK"] == PHONE["PK"]]
    assert item["direction"] == "out" and item["caseRef"] == "GM-1"
    assert item["SK"] == f"MSG#{item['at']}#{mid}"
    assert "7 minutes" in json.loads(item["payload"])["text"]
    assert any(r["PK"] == "OUTMSG#ack" and r["status"] == "SENT" for r in rows)


def test_retry_and_drill(table: Any) -> None:
    msg = OutboundMessage(PARTY, "reporter.ack", "drill", mode="drill", drill_id="d")
    fake = FakeAdapter()
    fake.send = Mock(side_effect=[TimeoutError, "ok"])
    with pytest.raises(TimeoutError):
        messenger.send(msg, table, {"fake": fake})
    assert messenger.send(msg, table, {"fake": fake}) == "ok"


def test_inject_retry(table: Any) -> None:
    data = {"phoneId": "p", "clientRequestId": "1", "kind": "text", "text": "Help"}
    sns = Mock()
    with pytest.raises(ValueError, match="Unknown"):
        sim_inject.inject(data, table, sns, "topic")
    table.put_item(Item=PHONE, ConditionExpression="attribute_not_exists(PK)")
    with pytest.raises(ValueError, match="Invalid"):
        sim_inject.inject(
            dict(data, kind="interactive", interactiveId="S|R|C|1|REACHED"), table, sns, "topic"
        )
    sns.publish.side_effect = [TimeoutError, {}]
    with pytest.raises(TimeoutError):
        sim_inject.inject(data, table, sns, "topic")
    result = sim_inject.inject(data, table, sns, "topic")
    assert sim_inject.inject(data, table, sns, "topic") == result
    first, second = sns.publish.call_args_list
    assert first == second and json.loads(first.kwargs["Message"])["messageId"] == result["id"]
    [item] = [r for r in table.scan()["Items"] if r["SK"].startswith("MSG#")]
    assert item["id"] == result["id"] and item["direction"] == "in"


def test_partial_batch_and_double_tap(table: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wa_inbound, "_resources", lambda: (table, b"test"))
    handle = Mock(side_effect=[TimeoutError, None, None])
    monkeypatch.setattr(wa_inbound.intake, "handle", handle)

    def record(mid: str, data: dict) -> dict:
        event = build_inbound_event(PHONE, data)
        return {"messageId": mid, "body": json.dumps({"Message": json.dumps(event)})}

    tap = {"kind": "interactive", "interactiveId": "F|R|C|RESP|Y", "contextMessageId": "x"}
    text = record("1", {"kind": "text", "text": "Help"})
    records = [text, record("2", tap), record("3", tap), {"messageId": "4", "body": "bad"}]
    assert wa_inbound.handler({"Records": records}, None)["batchItemFailures"] == [
        {"itemIdentifier": "1"},
        {"itemIdentifier": "4"},
    ]
    assert wa_inbound.handler({"Records": [text]}, None)["batchItemFailures"] == [
        {"itemIdentifier": "1"}
    ]
    assert handle.call_count == 2
    # The visibility timeout exceeds the lease. Reclaim once, then suppress a duplicate.
    later = delivery.time() + 120
    monkeypatch.setattr(delivery, "time", lambda: later)
    assert wa_inbound.handler({"Records": [text, text]}, None) == {"batchItemFailures": []}
    assert handle.call_count == 3
