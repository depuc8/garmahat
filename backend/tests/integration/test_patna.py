from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from re import fullmatch
from subprocess import run
from typing import Any
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import boto3
import pytest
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
