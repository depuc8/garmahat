from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from re import fullmatch
from subprocess import run
from typing import Any
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import boto3
import pytest
from boto3.dynamodb.conditions import Key
from botocore.client import BaseClient

from garmahat.adapters.dynamo import CaseRepository
from garmahat.adapters.eum_social import parse
from garmahat.adapters.sim import build_inbound_event
from garmahat.config import Configuration
from garmahat.jobs.weather import refresh
from garmahat.services.parties import resolve
from garmahat.testing.clock import FakeClock

pytestmark = pytest.mark.ddb
ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def table(ddb: BaseClient, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    for key, value in {
        "AWS_ENDPOINT_URL_DYNAMODB": ddb.meta.endpoint_url,
        "UV_OFFLINE": "1",
        "AWS_ACCESS_KEY_ID": "local",
        "AWS_SECRET_ACCESS_KEY": "local",
        "AWS_CONFIG_FILE": "/dev/null",
        "AWS_SHARED_CREDENTIALS_FILE": "/dev/null",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    resource = boto3.Session().resource(
        "dynamodb", region_name="ap-south-1", endpoint_url=ddb.meta.endpoint_url
    )

    def keys(pk: str, sk: str) -> list[dict]:
        return [{"AttributeName": pk, "KeyType": "HASH"}, {"AttributeName": sk, "KeyType": "RANGE"}]

    table = resource.create_table(
        TableName=f"patna-{uuid4().hex}",
        BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[
            {"AttributeName": k, "AttributeType": "S"} for k in ("PK", "SK", "GSI2PK", "GSI2SK")
        ],
        KeySchema=keys("PK", "SK"),
        GlobalSecondaryIndexes=[
            {
                "IndexName": "GSI2",
                "KeySchema": keys("GSI2PK", "GSI2SK"),
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
    )
    try:
        monkeypatch.setenv("TABLE_NAME", table.name)
        yield table
    finally:
        table.delete()


def test_relocate_moves_seeded_places_and_keeps_live_state(table: Any) -> None:
    run(["make", "seed"], cwd=ROOT, check=True)
    shelters = table.query(
        IndexName="GSI2", KeyConditionExpression=Key("GSI2PK").eq("SHELTER#patna")
    )["Items"]
    first = shelters[0]
    # An item seeded before the coordinates changed, whose beds changed since.
    table.update_item(
        Key={"PK": first["PK"], "SK": "META"},
        UpdateExpression="SET #l = :old, geohash = :g, GSI2SK = :sk, freeBeds = :beds",
        ExpressionAttributeNames={"#l": "location"},
        ExpressionAttributeValues={
            ":old": {"lat": Decimal("25.633"), "lng": Decimal("85.137")},
            ":g": "old",
            ":sk": f"z00-old#{first['id']}",
            ":beds": 3,
        },
    )
    run(["make", "seed-relocate"], cwd=ROOT, check=True)
    after = table.get_item(Key={"PK": first["PK"], "SK": "META"}, ConsistentRead=True)["Item"]
    assert after["location"] == first["location"]
    assert (after["geohash"], after["GSI2SK"]) == (first["geohash"], first["GSI2SK"])
    assert after["freeBeds"] == 3
    assert table.scan(Select="COUNT", ConsistentRead=True)["Count"] == len(
        table.scan(ConsistentRead=True)["Items"]
    )


def test_patna_seed_and_weather(table: Any) -> None:
    run(["make", "seed"], cwd=ROOT, check=True)
    rows = table.scan(ConsistentRead=True)["Items"]
    run(["make", "seed"], cwd=ROOT, check=True)
    assert table.scan(Select="COUNT", ConsistentRead=True)["Count"] == len(rows)
    config = Configuration.from_table(table, "patna")
    assert len(config.zones) == 12
    assert config.config.languages == ["hi-IN", "en-IN"]
    assert len(config.config.items) == 5
    volunteers = {row["name"]: row for row in rows if row["PK"].startswith("VOL#")}
    assert len(volunteers) == 40
    for name, row in volunteers.items():
        assert (row["cityId"], row["activeCount"], row["maxActive"]) == ("patna", 0, 1)
        assert row["onDuty"] == (name in {"Aman", "Neha", "Kabir", "Priya"})
        assert ("GSI2PK" in row) == row["onDuty"]
        if row["channel"] == "web":
            assert fullmatch(r"\+91 00000 0[0-9]{4}", row["fakeNumber"])
    assert volunteers["Priya"]["channel"] == "web"
    for prefix, count in {"ONDUTY": 4, "SHELTER": 20, "CP": 6, "HOTSPOT": 25}.items():
        indexed = table.query(
            IndexName="GSI2",
            KeyConditionExpression="GSI2PK = :key",
            ExpressionAttributeValues={":key": f"{prefix}#patna"},
        )["Items"]
        assert len(indexed) == count
        for row in indexed:
            assert row["GSI2SK"] == f"{row['zoneId']}#{row['id']}"
            assert len(row["geohash"]) == 7
            if prefix == "CP":
                assert set(row["stock"]) == set(config.config.items)

    phones = {r["PK"].split("#")[1]: r for r in rows if r["PK"].startswith("SIMPHONE#")}
    assert set(phones) == {
        "riya",
        "aman",
        "neha",
        "kabir",
        "caretaker",
        "meera",
        "zz-smoke",
        "zz-ui",
    }
    repo = CaseRepository(table.meta.client, table.name, FakeClock())
    for phone_id in ("aman", "neha", "kabir"):
        phone = phones[phone_id]
        event = build_inbound_event(phone, {"kind": "text", "text": "hello"})
        party, _ = resolve(table, repo, parse(event, b"test")[0], b"test")
        row = volunteers[phone["label"]]
        assert (party.id, party.channel, party.role) == (phone_id, "sim", "volunteer")
        assert row["party"] == {"id": party.id, "channel": party.channel, "role": party.role}
        assert phone["entityId"] == row["id"]
    [women] = [r for r in rows if r.get("caretakerParty", {}).get("id") == "caretaker"]
    assert women["type"] == "WOMEN"
    assert phones["caretaker"]["entityId"] == women["id"]

    hourly_start = datetime(2026, 12, 17, 18)
    times = [(hourly_start + timedelta(hours=i)).isoformat() for i in range(14)]
    report = {
        "current": {"time": times[0], "temperature_2m": 10.5, "apparent_temperature": 8},
        "hourly": {"time": times, "temperature_2m": list(range(14, 0, -1))},
    }
    http = Mock(return_value=[report] * len(config.zones))
    now = datetime(2026, 12, 17, 13, tzinfo=UTC)
    assert refresh(table, http, now=now) == 12
    url = urlsplit(http.call_args.args[0])
    assert url.hostname == "api.open-meteo.com"
    assert len(parse_qs(url.query)["latitude"][0].split(",")) == 12
    assert http.call_args.kwargs == {"timeout": 5}
    assert refresh(table, http, now=now) == 0
    http.side_effect = [TimeoutError, [{"current": {}}]]
    for offset in (30, 60):
        assert refresh(table, http, now=now + timedelta(minutes=offset)) == 0
    for zone in config.zones:
        item = table.get_item(
            Key={"PK": "CITY#patna", "SK": f"WX#{zone.zone_id}"}, ConsistentRead=True
        )["Item"]
        assert (item["temperatureC"], item["apparentC"], item["tonightMinC"]) == (10.5, 8, 1)
        assert item["fetchedAt"] == "2026-12-17T13:00:00.000000Z"
        assert item["attribution"] == "Weather data by Open-Meteo.com (CC BY 4.0)"


@pytest.mark.parametrize("eligible", [True, False])
def test_dispatch_workflow(
    table: Any, ddb: BaseClient, eligible: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json
    from decimal import Decimal

    from garmahat.adapters.channel import PartyRef
    from garmahat.adapters.dynamo import ConditionFailed
    from garmahat.contracts import InboundMessage
    from garmahat.handlers.workflow import apply
    from garmahat.services import dispatch, intake, workflow
    from garmahat.services.case import stamp

    clock = FakeClock()
    repo = CaseRepository(ddb, table.name, clock)
    config = Configuration.from_file(ROOT / "tools/seed/data/patna-config.json").config
    config.timer_scale = Decimal("0.5")
    config.timers.update(offerTtlS=20, maxRounds=2, roundSize=2)
    repo.commit(
        repo.put("CITY#patna", configVersion=1),
        repo.put("CITY#patna", "CONFIG#1", **config.model_dump(by_alias=True)),
    )
    for index in range(6):
        vid = f"v{index}"
        repo.commit(
            repo.put(
                f"VOL#{vid}",
                volunteerId=vid,
                GSI2PK="ONDUTY#patna",
                GSI2SK=vid,
                cityId="other" if index == 0 else "patna",
                activeCount=int(index == 1),
                maxActive=1,
                onDuty=eligible and index != 2,
                bag={"blanket": 1},
                lastPos={"lat": 25, "lng": 85 + Decimal("0.002") * index},
                lastPosAt=stamp(clock.now()),
            )
        )
    message = InboundMessage.model_validate(
        {
            "channel": "web",
            "channel_message_id": "test",
            "received_at": clock.now(),
            "sender": {"phone_hash": None},
            "kind": "text",
            "text": "blanket, saans le rahe hain",
            "location": {"lat": 25, "lng": 85, "source": "browser"},
        }
    )
    event = intake.record(
        message,
        PartyRef("id", "reporter", "web"),
        repo.put("PARTY#id"),
        table,
        repo,
        intake.DEFAULT_GEOCODER,
    )
    cid = event.payload["case_id"]
    client = Mock()
    client.publish.return_value = {"MessageId": "alert"}
    monkeypatch.setenv("CASE_WORKFLOW_ARN", "machine")
    monkeypatch.setenv("ALARM_TOPIC", "topic")
    monkeypatch.setattr(boto3, "client", lambda _: client)
    intake.publish(table, event)
    intake.publish(table, event)
    start = {"caseId": cid, "epoch": 1}
    client.start_execution.assert_called_once_with(
        stateMachineArn="machine", name=f"{cid}-1", input=json.dumps(start)
    )

    def run_action(action: str) -> None:
        task = workflow.decision(repo, start)
        assert task["action"] == action
        apply(repo, table, task)
        apply(repo, table, task)

    for action in ("INITIALIZE", "TRIAGE", "DISPATCH", "OFFER"):
        run_action(action)
    if eligible:
        for number in (1, 2):
            task = workflow.decision(repo, start)
            assert task["kind"] == "ROUND" and task["seconds"] == 10
            prefix = f"OFFER#1#{number}#"
            offers = list(repo.query(f"CASE#{cid}", prefix))
            assert [o["volunteerId"] for o in offers] == ["v3", "v4"]
            first = offers[0]
            assert first["offerId"] == f"{cid}.1.{number}.v3"
            assert first["rank"] == 1 and first["GSI4PK"] == "VOLPENDING#v3"
            assert first["expiresAt"] == first["GSI4SK"] == task["deadline"]
            with pytest.raises(ConditionFailed):
                dispatch.expire_round(repo, repo.get(cid), repo.read(cid))
            clock.advance(10)
            run_action("FINISH_ROUND")
            for offer in repo.query(f"CASE#{cid}", prefix):
                assert offer["state"] == "EXPIRED" and "GSI4PK" not in offer
            assert first["ranking"]["recentPassOverride"] == (number == 2)
            if number == 1:
                # The unused third candidate signs off. Only the two timeouts remain.
                table.update_item(
                    Key={"PK": "VOL#v5", "SK": "META"},
                    UpdateExpression="SET onDuty = :off",
                    ConditionExpression="onDuty = :on",
                    ExpressionAttributeValues={":on": True, ":off": False},
                )
                run_action("OFFER")
    run_action("ESCALATE")
    run_action("ALERT")
    assert repo.get(cid).state == "ESCALATED"
    client.publish.assert_called_once_with(TopicArn="topic", Message=json.dumps(start))
    if eligible:
        run_action("OFFER")
        case = repo.get(cid)
        stale = repo.read(cid)
        clock.advance(10)
        repo.commit(repo.update(case, {"state": "ASSIGNED", "activeAssignment": 1}))
        with pytest.raises(ConditionFailed):
            dispatch.expire_round(repo, case, stale)
        assert workflow.decision(repo, start)["action"] == "DONE"
    else:
        assert workflow.decision(repo, start)["kind"] == "NO_VOLUNTEER"


@pytest.mark.parametrize(
    ("level", "size", "ttl"),
    [("CRITICAL", 3, 120), ("HIGH", 2, 240), ("MEDIUM", 1, 240), ("LOW", 1, 240)],
)
def test_patna_ranked_offers(table: Any, ddb: BaseClient, level: str, size: int, ttl: int) -> None:
    from decimal import Decimal

    from garmahat.services.dispatch import offer_round

    run(["make", "seed"], cwd=ROOT, check=True)
    clock = FakeClock()
    repo = CaseRepository(ddb, table.name, clock)
    ids = {}
    for vol in repo.query("ONDUTY#patna", "", index="GSI2"):
        zone = vol["zoneId"][:3]
        ids[zone] = vol["volunteerId"]
        # Leave the closest volunteer without stock. Keep the actual seed pins.
        table.update_item(
            Key={"PK": vol["PK"], "SK": "META"},
            UpdateExpression="SET travelMode = :mode, bag = :bag",
            ConditionExpression="onDuty = :on",
            ExpressionAttributeValues={
                ":mode": "TWO_WHEELER",
                ":bag": {} if zone == "z09" else {"blanket": 1},
                ":on": True,
            },
        )
    repo.commit(
        repo.put(
            "CASE#seed",
            caseId="seed",
            shortRef="GM-0001",
            mode="real",
            cityId="patna",
            state="DISPATCHING",
            version=1,
            createdAt=clock.now().isoformat(),
            dispatchLadderS=720,
            noVolunteerS=60,
            urgencyLevel=level,
            needs=[{"item": "blanket", "quantity": 2}],
            location={"point": {"lat": Decimal("25.608"), "lng": Decimal("85.176")}},
        )
    )
    offer_round(repo, repo.get("seed"), repo.read("seed"))
    offers = sorted(repo.query("CASE#seed", "OFFER#1#1#"), key=lambda o: o["rank"])
    assert [o["volunteerId"] for o in offers] == [ids["z10"], ids["z11"], ids["z08"]][:size]
    for offer in offers:
        assert datetime.fromisoformat(offer["expiresAt"]) == clock.now() + timedelta(seconds=ttl)
        reason = offer["ranking"]
        assert reason["itemsCovered"] == ["blanket"] and reason["stockFit"] == Decimal("0.5")
        assert reason["timeSource"] == "straight_line_fallback"
        assert reason["timeBucket"] == reason["effectiveTimeS"] // 120
        assert reason["maxTravelS"] == 1500 and not reason["recentPassOverride"]
        assert "phone" not in str(offer).lower() and "+91" not in str(offer)
        vol_name = str(repo.read_item(f"VOL#{offer['volunteerId']}")["name"])
        assert offer["volunteerName"] == vol_name.split()[0]
