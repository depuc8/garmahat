import io
import json
import logging
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from typing import Any
from unittest.mock import Mock
from uuid import uuid4

import boto3
import pytest
from botocore.client import BaseClient
from botocore.config import Config
from ulid import ULID

from garmahat.adapters import delivery
from garmahat.adapters.channel import OutboundMessage, PartyRef
from garmahat.adapters.dynamo import CaseRepository
from garmahat.adapters.eum_social import parse
from garmahat.adapters.fake import FakeAdapter
from garmahat.adapters.geocode import AmazonLocationGeocoder, geohash7
from garmahat.adapters.sim import SimAdapter, build_inbound_event
from garmahat.handlers import sim_inject, wa_inbound
from garmahat.services import intake, messenger
from garmahat.testing.clock import FakeClock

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
    # AppSync AWSJSON: an object, never a pre-encoded string (it would be encoded twice).
    assert isinstance(result["payload"], dict)
    first, second = sns.publish.call_args_list
    assert first == second and json.loads(first.kwargs["Message"])["messageId"] == result["id"]
    [item] = [r for r in table.scan()["Items"] if r["SK"].startswith("MSG#")]
    assert item["id"] == result["id"] and item["direction"] == "in"


def test_partial_batch_and_double_tap(table: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wa_inbound, "_resources", lambda: (table, b"test", Mock()))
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


TEXT = {"kind": "text", "text": "Help"}
PIN = {"kind": "location", "location": {"lat": 25.6, "lng": 85.1}}
VOICE = {"kind": "audio", "mediaKey": "sim/p/clip", "mimeType": "audio/ogg"}


@pytest.fixture
def clock(table: Any, ddb: BaseClient, monkeypatch: pytest.MonkeyPatch) -> FakeClock:
    for item in (PHONE, dict(PHONE, PK="SIMPHONES", SK="PHONE#p")):
        table.put_item(Item=item, ConditionExpression="attribute_not_exists(PK)")
    clock = FakeClock()
    repo = CaseRepository(ddb, table.name, clock)
    monkeypatch.setattr(wa_inbound, "_resources", lambda: (table, b"test", repo))
    return clock


def inbound(data: dict) -> dict:
    event = build_inbound_event(PHONE, data)
    return {"messageId": event["messageId"], "body": json.dumps({"Message": json.dumps(event)})}


def receive(*records: dict) -> None:
    assert wa_inbound.handler({"Records": records}, None) == {"batchItemFailures": []}


def items(table: Any, pk: str = "", sk: str = "") -> list[dict]:
    rows = table.scan(ConsistentRead=True)["Items"]
    return sorted(
        [r for r in rows if r["PK"].startswith(pk) and r["SK"].startswith(sk)],
        key=lambda r: r["SK"],
    )


def test_intake_burst(
    table: Any, clock: FakeClock, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    caplog.set_level(logging.INFO)
    events = []
    monkeypatch.setattr(intake, "on_case_event", events.append)
    first = inbound(TEXT)
    receive(first, first, inbound(TEXT), inbound(TEXT))
    [case] = items(table, "CASE#", "META")
    assert (case["cityId"], case["night"], case["awaiting"]) == ("patna", "2026-12-16", "LOCATION")
    assert case["eventSeq"] == 3
    assert len(items(table, "CASE#", "EVT#")) == len(items(table, "REPORT#")) == 3
    assert [e.type for e in events] == ["case.created", "case.content_added", "case.content_added"]
    assert all(set(e.payload) == {"case_id", "report_id"} for e in events)
    ack, ask = items(table, PHONE["PK"], "MSG#")
    assert ack["direction"] == "out" and ack["caseRef"] == case["shortRef"]
    assert json.loads(ack["payload"])["text"] == messenger.CATALOGUE["reporter.ack"]["en"]
    assert ask["kind"] == "location_request"
    assert json.loads(ask["payload"])["body"] == messenger.CATALOGUE["reporter.ask_location"]["en"]
    assert "910000000001" not in caplog.text and PHONE["number"] not in caplog.text
    clock.advance(600)
    receive(inbound(TEXT))
    assert len(items(table, "CASE#", "META")) == 1
    clock.advance(601)
    receive(inbound(TEXT), first)
    assert len(items(table, "CASE#", "META")) == 2
    assert len(events) == 5


def test_pin_voice_and_new_reports(table: Any, clock: FakeClock) -> None:
    clock.advance(9000)
    receive(inbound(PIN))
    [case] = items(table, "CASE#", "META")
    assert case["awaiting"] == "CONTENT" and case["night"] == "2026-12-17"
    assert case["location"]["address"] == "near 25.6,85.1"
    assert len(case["location"]["geohash7"]) == 7
    ack, ask = items(table, PHONE["PK"], "MSG#")
    assert "30 days" in ack["payload"] and "What did you see?" in ask["payload"]
    receive(inbound(VOICE))
    [case] = items(table, "CASE#", "META")
    assert "awaiting" not in case and case["eventSeq"] == 2
    [voice] = [r for r in items(table, "REPORT#") if r["kind"] == "audio"]
    assert voice["media"]["channel_media_id"] == "sim-sim/p/clip"
    receive(inbound(dict(PIN, location={"lat": 25.61, "lng": 85.1})))
    receive(inbound(dict(TEXT, text="Ek aur aadmi hai")))
    assert len(items(table, "CASE#", "META")) == 3
    [phone] = items(table, PHONE["PK"], "META")
    assert phone["language"] == "hi-Latn"
    assert "Shukriya" in items(table, PHONE["PK"], "MSG#")[-2]["payload"]


def test_concurrent_create(table: Any, clock: FakeClock, monkeypatch: pytest.MonkeyPatch) -> None:
    barrier = Barrier(2)
    original = intake.CaseService.create

    def race(self: Any, *args: Any, **kwargs: Any) -> Any:
        barrier.wait(timeout=5)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(intake.CaseService, "create", race)
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(receive, [inbound(PIN), inbound(VOICE)]))
    [case] = items(table, "CASE#", "META")
    assert "awaiting" not in case and case["eventSeq"] == 2 and case["location"]
    assert len(items(table, "REF#")) == 1


def test_resume_after_commit(table: Any, clock: FakeClock, monkeypatch: pytest.MonkeyPatch) -> None:
    hook = Mock(side_effect=[TimeoutError, None])
    monkeypatch.setattr(intake, "on_case_event", hook)
    record = inbound(TEXT)
    assert wa_inbound.handler({"Records": [record]}, None)["batchItemFailures"]
    later = delivery.time() + 120
    monkeypatch.setattr(delivery, "time", lambda: later)
    clock.advance(601)
    receive(record)
    assert hook.call_args_list[0] == hook.call_args_list[1]
    _, pepper, repo = wa_inbound._resources()
    [message] = parse(record, pepper)
    intake.handle(message, table=table, repo=repo, pepper=pepper)
    assert hook.call_count == 2
    assert len(items(table, "CASE#", "EVT#")) == 1
    assert len(items(table, PHONE["PK"], "MSG#")) == 2


def test_whatsapp_party(table: Any, clock: FakeClock) -> None:
    record = json.loads((Path(__file__).parents[1] / "fixtures/eum/text.json").read_text())
    record["body"] = record["body"].replace("Help", "मदद")
    receive(record)
    [party] = items(table, "PARTY#")
    assert party["PK"] == "PARTY#" + parse(record, b"test")[0].sender.phone_hash
    assert party["language"] == "hi-Deva"
    assert "910000000001" not in str(items(table))
    assert not items(table, PHONE["PK"], "MSG#")


def test_places_failure(table: Any, clock: FakeClock) -> None:
    assert geohash7(42.6, -5.6) == "ezs42e4"
    client = Mock()
    client.reverse_geocode.side_effect = TimeoutError
    [pin] = parse(inbound(PIN), b"test")
    _, pepper, repo = wa_inbound._resources()
    intake.handle(
        pin, table=table, repo=repo, pepper=pepper, geocoder=AmazonLocationGeocoder(client)
    )
    client.reverse_geocode.assert_called_once_with(QueryPosition=[85.1, 25.6], MaxResults=1)
    [case] = items(table, "CASE#", "META")
    assert case["location"]["address"] == "near 25.6,85.1"


def test_closed_case_and_privacy(
    table: Any, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    events = []
    monkeypatch.setattr(intake, "on_case_event", events.append)
    receive(inbound(dict(TEXT, text="मदद " + PHONE["number"])))
    [report] = items(table, "REPORT#")
    assert report["text"] == "मदद [phone]"
    assert PHONE["number"] not in events[0].model_dump_json()
    ack, _ = items(table, PHONE["PK"], "MSG#")
    assert json.loads(ack["payload"])["text"] == messenger.CATALOGUE["reporter.ack"]["hi-Deva"]

    _, _, repo = wa_inbound._resources()
    cancel = events[0].model_copy(update={"event_id": str(ULID()), "type": "case.cancelled"})
    intake.CaseService(repo).transition(repo.get(report["caseId"]), cancel, "CANCELLED")
    receive(inbound(VOICE))
    assert len(items(table, "CASE#", "META")) == 2
    ack, question = items(table, PHONE["PK"], "MSG#")[-2:]
    assert json.loads(ack["payload"])["text"] == messenger.CATALOGUE["reporter.ack"]["hi-Deva"]
    assert question["kind"] == "location_request"


@pytest.mark.parametrize("pin", [True, False])
def test_workflow_intake(table: Any, clock: FakeClock, ddb: BaseClient, pin: bool) -> None:
    from decimal import Decimal

    from garmahat.config import Configuration
    from garmahat.services.workflow import decision
    from garmahat.services.workflow_intake import initialize, location_timeout, triage

    path = Path(__file__).resolve().parents[3] / "tools/seed/data/patna-config.json"
    config = Configuration.from_file(path).config
    config.timer_scale = Decimal("0.1")
    repo = CaseRepository(ddb, table.name, clock)
    repo.commit(
        repo.put("CITY#patna", configVersion=1),
        repo.put("CITY#patna", "CONFIG#1", **config.model_dump(by_alias=True)),
    )
    receive(inbound(PIN if pin else TEXT))
    cid = items(table, "CASE#", "META")[0]["caseId"]
    event = {"caseId": cid, "epoch": 1}
    initialize(repo, repo.get(cid))
    if pin:
        assert decision(repo, event)["seconds"] == 3
        clock.advance(3)
    assert decision(repo, event)["action"] == "TRIAGE"
    triage(repo, repo.get(cid), 1)
    record = repo.read(cid, "TRIAGE#1")["record"]
    assert record["engine"] == "stub"
    assert record["score_breakdown"]["level"] == repo.read(cid)["urgencyLevel"]
    if pin:
        assert record["score_breakdown"]["level_reason"] == "fallback_floor"
        assert decision(repo, event)["action"] == "DISPATCH"
        receive(inbound({"kind": "text", "text": "unresponsive"}))
        assert decision(repo, event)["action"] == "TRIAGE"
        triage(repo, repo.get(cid), 2)
        assert repo.read(cid)["urgencyLevel"] == "CRITICAL"
        assert len(repo.read(cid, "TRIAGE#2")["record"]["input_refs"]["report_ids"]) == 2
    else:
        assert decision(repo, event)["seconds"] == 12
        clock.advance(12)
        assert decision(repo, event)["action"] == "REMIND"
        location_timeout(repo, table, repo.get(cid), final=False)
        assert len(items(table, PHONE["PK"], "MSG#")) == 3
        assert decision(repo, event)["seconds"] == 168
        clock.advance(168)
        assert decision(repo, event)["action"] == "GIVE_UP"
        location_timeout(repo, table, repo.get(cid), final=True)
        assert decision(repo, event)["action"] == "DONE"
        assert "NEEDS_REVIEW" in repo.get(cid).flags


def test_intake_signals_after_commit(
    table: Any, clock: FakeClock, ddb: BaseClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from garmahat.services import workflow

    class Exists(Exception):
        pass

    client = Mock()
    client.exceptions.ExecutionAlreadyExists = Exists
    client.start_execution.side_effect = Exists
    repo = CaseRepository(ddb, table.name, clock)
    monkeypatch.setenv("CASE_WORKFLOW_ARN", "machine")
    monkeypatch.setenv("CASE_SIGNAL_ARN", "signal")
    monkeypatch.setattr(workflow, "repository", lambda: repo)

    def invoke(**kwargs: Any) -> dict:
        assert kwargs["FunctionName"] == "signal"
        assert json.loads(kwargs["Payload"]) == {"caseId": cid}
        workflow.notify(json.loads(kwargs["Payload"]), None)
        return {}

    client.invoke.side_effect = invoke
    monkeypatch.setattr(boto3, "client", lambda _: client)
    receive(inbound(TEXT))
    cid = items(table, "CASE#", "META")[0]["caseId"]
    client.start_execution.assert_called_once()
    for kind, data in [("LOCATION", PIN), ("ROUND", TEXT)]:
        seen = repo.get(cid).event_seq
        workflow.arm(repo, client, {"caseId": cid, "kind": kind, "seen": seen, "token": kind})
        receive(inbound(data))
        assert repo.get(cid).event_seq == seen + 1
        assert "wait" not in repo.read(cid)
        assert client.send_task_success.call_args.kwargs["taskToken"] == kind
    assert client.send_task_success.call_count == 2


def test_image_discard(table: Any, clock: FakeClock, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    receive(inbound({"kind": "image", "mediaKey": "sim-media/p/discard", "mimeType": "image/png"}))
    assert len(caplog.records) == 1
    assert caplog.records[0].message.startswith("media.image_discarded messageId=")
    assert "sim-media/p/discard" not in caplog.text
    assert len(items(table)) == 2  # The simulated phone and its directory row.


def test_voice_is_collected_before_triage(
    table: Any, ddb: BaseClient, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    from garmahat.handlers.media_processor import collect
    from garmahat.services.workflow import decision

    receive(inbound(PIN), inbound(VOICE), inbound(TEXT))
    [case] = items(table, "CASE#", "META")
    cid = case["caseId"]
    repo = CaseRepository(ddb, table.name, clock)
    repo.commit(
        repo.update(
            repo.get(cid),
            {
                "state": "NEW",
                "contentUntil": case["createdAt"],
            },
        )
    )
    event = {"caseId": cid, "epoch": 1}
    selected = decision(repo, event)
    assert selected["action"] == "TRANSCRIBE"
    report = repo.read_item("REPORT#" + selected["reportId"])
    s3 = Mock()
    items_at_boundary = [
        {"type": "pronunciation", "end_time": "120", "alternatives": [{"content": "Help"}]},
        {"type": "pronunciation", "end_time": "121", "alternatives": [{"content": "extra"}]},
    ]
    s3.get_object.return_value = {
        "Body": io.BytesIO(json.dumps({"results": {"items": items_at_boundary}}).encode())
    }
    collect(repo, s3, "media", repo.get(cid), report, completed=True)
    after = decision(repo, event)
    assert after["action"] == "TRIAGE" and after["seen"] == selected["seen"] + 1
    assert repo.read_item(report["PK"])["text"] == "Help"
    monkeypatch.setattr(messenger, "repository", lambda: repo)
    monkeypatch.setattr(messenger.boto3, "resource", lambda _: Mock(Table=Mock(return_value=table)))
    messenger.voice_cut_notice(selected, None)
    messenger.voice_cut_notice(selected, None)
    [notice] = [r for r in items(table, PHONE["PK"], "MSG#") if "2 minutes" in r["payload"]]
    assert notice["kind"] == "text"
