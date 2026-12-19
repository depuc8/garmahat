"""Walkthrough commands use DynamoDB Local and an injected simSend transport."""

from collections.abc import Iterator
from datetime import timedelta
from decimal import Decimal
from importlib import import_module
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import boto3
import pytest
from botocore.client import BaseClient
from botocore.config import Config
from tools.scenario import s2, s5, s7
from tools.scenario.__main__ import main
from tools.scenario.common import RESET_HINT, scan
from tools.smoke.smoke import SEND

from garmahat.adapters.channel import PartyRef
from garmahat.adapters.dynamo import CaseRepository, encode
from garmahat.contracts import InboundMessage
from garmahat.domain.seed_values import SEED_BAG
from garmahat.services import caretaker
from garmahat.services.case import stamp
from garmahat.services.routing import distance
from garmahat.testing.clock import FakeClock
from tests.integration.conftest import make_table

pytestmark = pytest.mark.ddb
CITY = "CITY#patna"


@pytest.fixture
def stage(ddb: BaseClient, monkeypatch: pytest.MonkeyPatch) -> Iterator[CaseRepository]:
    monkeypatch.delenv("FORCE", raising=False)
    monkeypatch.delenv("SCALE", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3] / "tools" / "seed"))
    table = make_table(ddb, ("GSI2",))
    resource = boto3.Session(aws_access_key_id="local", aws_secret_access_key="local").resource(
        "dynamodb",
        endpoint_url=ddb.meta.endpoint_url,
        region_name="ap-south-1",
        config=Config(proxies={}),
    )
    try:
        import_module("patna").seed(resource.Table(table))
        yield CaseRepository(ddb, table, FakeClock())
    finally:
        resource.meta.client.close()
        ddb.delete_table(TableName=table)


def unexpected_sender() -> Any:
    pytest.fail("This command must not authenticate or send simulator messages")


@pytest.fixture
def messages(stage: CaseRepository) -> tuple[list[dict], Any]:
    sent = []

    def send(query: str, variables: dict, timeout: float) -> dict:
        assert query == SEND
        assert timeout > 0
        data = variables["input"]
        sent.append(data)
        if data["kind"] == "location":
            stage.commit(stage.put("SESSION#sim#riya", caseId="riya-case", msgCount=1))
        return {"simSend": {"id": str(len(sent))}}

    return sent, lambda: send


def danapur_id() -> str:
    return import_module("patna").stable_id("patna", "SHELTER", "shelter-01")


def duty_roster(stage: CaseRepository) -> dict[str, dict]:
    return {
        vol["name"]: stage.read_item(vol["PK"])
        for vol in scan(stage, "VOL#", "name", "onDuty")
        if vol["onDuty"]
    }


def test_s2_prepares_race_and_sends_pin_then_text(
    stage: CaseRepository, messages: tuple[list[dict], Any], capsys: pytest.CaptureFixture
) -> None:
    aman = stage.read_item("SIMPHONE#aman")["entityId"]
    stage.client.update_item(
        TableName=stage.table,
        Key=encode({"PK": f"VOL#{aman}", "SK": "META"}),
        UpdateExpression="SET bag = :bag, activeCount = :count",
        ExpressionAttributeValues=encode({":bag": {}, ":count": 1}),
    )
    sent, sender = messages
    assert main(["s2"], repo=stage, sender=sender) == 0
    roster = duty_roster(stage)
    assert roster.keys() == {name.title() for name in s2.POSITIONS}
    pin = dict(zip(("lat", "lng"), s2.PIN, strict=True))
    for name, vol in roster.items():
        lat, lng, mode = s2.POSITIONS[name.lower()]
        assert distance({"lat": lat, "lng": lng}, vol["lastPos"]) < 1
        assert vol["travelMode"] == mode
        assert vol["bag"] == SEED_BAG and vol["activeCount"] == 0
        assert vol["GSI2PK"] == "ONDUTY#patna"
        assert vol["lastPosAt"] == "2026-12-17T00:00:00.000000Z"
        assert vol["channel"] == ("sim" if name in ("Aman", "Neha", "Kabir") else "web")
    # Round 1 pair: Priya walking close by, Aman further out on a two-wheeler.
    assert distance(pin, roster["Priya"]["lastPos"]) <= 300
    assert 1000 <= distance(pin, roster["Aman"]["lastPos"]) <= 1500
    # The far crowd stays on the map but outside a 4 km, 25 minute round 1.
    assert distance(pin, roster["Dev"]["lastPos"]) > 4000
    assert [(msg["phoneId"], msg["kind"]) for msg in sent] == [
        ("riya", "location"),
        ("riya", "text"),
    ]
    assert sent[0]["location"] == pin
    assert sent[1]["text"] == s2.TEXT
    assert "Priya (volunteer web view) and Aman (simulated phone)" in capsys.readouterr().out


def test_s2_noreport_places_roster_without_sending(
    stage: CaseRepository, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    monkeypatch.setenv("NOREPORT", "1")
    assert main(["s2"], repo=stage, sender=unexpected_sender) == 0
    assert duty_roster(stage).keys() == {name.title() for name in s2.POSITIONS}
    assert "Send the report from Deepak's phone" in capsys.readouterr().out


def test_s3_and_timers_restore_preserve_previous_config(
    stage: CaseRepository,
    messages: tuple[list[dict], Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
) -> None:
    old = stage.read_item(CITY, "CONFIG#1")
    sent, sender = messages
    assert main(["s3"], repo=stage, sender=sender) == 0
    assert stage.read_item(CITY)["configVersion"] == 2
    scaled = stage.read_item(CITY, "CONFIG#2")
    assert scaled == old | {"SK": "CONFIG#2", "timerScale": Decimal("0.1")}
    assert duty_roster(stage).keys() == {"Kabir"}
    assert sent[0]["location"] == {"lat": 25.6196, "lng": 85.1452}
    assert "72 s" in capsys.readouterr().out
    monkeypatch.setenv("SCALE", "1")
    assert main(["timers"], repo=stage, sender=unexpected_sender) == 0
    assert stage.read_item(CITY)["configVersion"] == 3
    assert stage.read_item(CITY, "CONFIG#3") == old | {"SK": "CONFIG#3"}
    assert stage.read_item(CITY, "CONFIG#1") == old
    assert stage.read_item(CITY, "CONFIG#2") == scaled


def test_s7_even_forced_refuses_open_meera_case_and_leaves_closed_session(
    stage: CaseRepository,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
) -> None:
    stage.commit(
        stage.put("SESSION#sim#meera", caseId="medical", caseOpen=True),
        stage.put("CASE#medical", state="DISPATCHING", mode="real"),
        stage.put("CASE#medical", "REPORTER#meera", channel="sim"),
    )
    monkeypatch.setenv("FORCE", "1")
    assert main(["s7"], repo=stage, sender=unexpected_sender) == 1
    assert RESET_HINT in capsys.readouterr().out
    assert stage.read_item(CITY)["configVersion"] == 1

    stage.client.update_item(
        TableName=stage.table,
        Key=encode({"PK": "CASE#medical", "SK": "META"}),
        UpdateExpression="SET #state = :closed",
        ExpressionAttributeNames={"#state": "state"},
        ExpressionAttributeValues=encode({":closed": "CANCELLED"}),
    )
    assert main(["s7"], repo=stage, sender=unexpected_sender) == 0
    assert s7.PROMPT in capsys.readouterr().out
    assert duty_roster(stage).keys() == {"Aman", "Neha", "Kabir"}


def test_s5_prepares_only_danapur_beds_and_is_idempotent(
    stage: CaseRepository, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    def shelters() -> dict[str, dict]:
        return {row["PK"]: stage.read_item(row["PK"]) for row in scan(stage, "SHELTER#")}

    before = shelters()
    pk = f"SHELTER#{danapur_id()}"
    monkeypatch.setenv("SCALE", "0.1")
    assert main(["s5"], repo=stage, sender=unexpected_sender) == 0
    assert capsys.readouterr().out.strip() == s5.PROMPT
    stale_at = stamp(stage.clock.now() - timedelta(hours=6))
    prepared = shelters()
    assert prepared == before | {
        pk: before[pk] | {"freeBeds": 2, "bedsUpdatedAt": stale_at, "bedsSource": "text"}
    }
    config = stage.read_item(CITY)
    version = config["configVersion"]
    assert stage.read_item(CITY, f"CONFIG#{version}")["timerScale"] == Decimal("0.1")

    stage.clock.sleep(1)
    assert main(["s5"], repo=stage, sender=unexpected_sender) == 0
    assert shelters() == prepared
    assert stage.read_item(CITY) == config


def test_s5_retries_a_concurrent_bed_write(
    stage: CaseRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    commit = stage.commit
    pk = f"SHELTER#{danapur_id()}"
    competing_update = {
        "Update": {
            "TableName": stage.table,
            "Key": encode({"PK": pk, "SK": "META"}),
            "UpdateExpression": "SET bedsUpdatedAt = :now",
            "ConditionExpression": "attribute_exists(PK)",
            "ExpressionAttributeValues": encode({":now": stamp(stage.clock.now())}),
        }
    }
    attempts = 0

    def race(*writes: dict) -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            commit(competing_update)
        commit(*writes)

    monkeypatch.setattr(stage, "commit", race)
    assert main(["s5"], repo=stage, sender=unexpected_sender) == 0
    assert attempts == 2
    assert stage.read_item(pk)["freeBeds"] == 2


def test_s5_caretaker_reply_updates_prepared_shelter(
    stage: CaseRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(caretaker.messenger, "contact", Mock())
    assert main(["s5"], repo=stage, sender=unexpected_sender) == 0
    sid = danapur_id()
    pk = f"SHELTER#{sid}"
    assert caretaker.prompt(stage, None, sid, "coordinator", "s5-prompt")
    assert stage.read_item(pk, "PROMPT#s5-prompt")["caretakerId"] == "caretaker"
    now = stage.clock.now()
    caretaker.receive(
        stage,
        None,
        PartyRef(id="caretaker", role="shelter", channel="sim"),
        InboundMessage.model_validate(
            {
                "channel": "fake",
                "channel_message_id": "s5-reply",
                "received_at": now,
                "sender": {"phone_hash": None},
                "kind": "text",
                "text": "aaj saat bed khaali hain",
            }
        ),
    )
    site = stage.read_item(pk)
    assert (site["freeBeds"], site["bedsSource"], site["bedsUpdatedAt"]) == (7, "text", stamp(now))


@pytest.mark.parametrize("name", ["s2", "s3", "s5", "s7", "timers"])
def test_open_real_case_requires_force(
    name: str,
    stage: CaseRepository,
    messages: tuple[list[dict], Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
) -> None:
    stage.commit(stage.put("CASE#open", state="NEW", mode="real"))
    assert main([name], repo=stage, sender=unexpected_sender) == 1
    assert RESET_HINT in capsys.readouterr().out
    assert stage.read_item(CITY)["configVersion"] == 1
    if name == "s5":
        assert stage.read_item(f"SHELTER#{danapur_id()}")["bedsSource"] == "seed"

    monkeypatch.setenv("FORCE", "1")
    _, sender = messages
    assert main([name], repo=stage, sender=sender) == 0
    assert stage.read("open")["state"] == "NEW"
