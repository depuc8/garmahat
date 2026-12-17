import io
import json
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from urllib.request import Request

import pytest
from botocore.credentials import Credentials

from garmahat.handlers import rt_publisher, test_bot_bootstrap

NOW = datetime(2026, 12, 17, 20, 0, tzinfo=UTC)


def s(value: str) -> dict[str, str]:
    return {"S": value}


def n(value: float) -> dict[str, str]:
    return {"N": str(value)}


def case_image(**extra: Any) -> dict[str, Any]:
    return {
        "PK": s("CASE#C1"),
        "SK": s("META"),
        "caseId": s("C1"),
        "shortRef": s("GM-0001"),
        "cityId": s("patna"),
        "mode": s("real"),
        "state": s("ESCALATED"),
        "version": n(4),
        "queueRank": n(1),
        "createdAt": s("2026-12-17T19:00:00.000000Z"),
        "summaryEn": s("1 elderly man"),
        "reporterHash": s("must-not-leak"),
        "location": {"M": {"point": {"M": {"lat": n(25.6), "lng": n(85.1)}}, "address": s("x")}},
        **extra,
    }


def record(event: str, image: dict[str, Any], key: str = "NewImage") -> dict[str, Any]:
    keys = {"PK": image["PK"], "SK": image["SK"]}
    return {
        "eventName": event,
        "dynamodb": {"SequenceNumber": "7", "Keys": keys, key: image},
    }


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    monkeypatch.setenv("APPSYNC_URL", "https://example.invalid/graphql")
    credentials = Credentials("fake-key", "fake-secret", "fake-token")
    monkeypatch.setattr(
        rt_publisher, "get_session", lambda: SimpleNamespace(get_credentials=lambda: credentials)
    )
    posts: list[dict[str, Any]] = []

    def fake_post(request: Request, timeout: int) -> io.BytesIO:
        assert "/ap-south-1/appsync/aws4_request" in request.get_header("Authorization")
        body = json.loads(request.data)
        posts.append(body)
        name = body["query"].split("{")[1].split("(")[0].strip()
        return io.BytesIO(json.dumps({"data": {name: {"id": "x"}}}).encode())

    monkeypatch.setattr(rt_publisher, "urlopen", fake_post)
    return posts


def test_case_change_publishes_summary_without_private_fields(sent: list[dict[str, Any]]) -> None:
    result = rt_publisher.handler({"Records": [record("MODIFY", case_image())]}, None)
    assert result == {"batchItemFailures": []}
    (post,) = sent
    assert "publishCaseChange" in post["query"]
    change = post["variables"]["input"]
    summary = json.loads(change.pop("summary"))
    assert change == {
        "cityId": "patna",
        "mode": "REAL",
        "caseId": "C1",
        "version": 4,
        "removed": False,
    }
    assert summary == {
        "id": "C1",
        "shortRef": "GM-0001",
        "state": "ESCALATED",
        "urgencyLevel": "CRITICAL",
        "urgencyScore": 0,
        "medicalFlag": False,
        "point": {"lat": 25.6, "lng": 85.1},
        "peopleSummary": "1 elderly man",
        "createdAt": "2026-12-17T19:00:00.000000Z",
        "escalated": True,
        "assignedVolunteerName": None,
        "flags": [],
    }
    assert "must-not-leak" not in json.dumps(post)


def test_case_removal_and_cases_without_a_city(sent: list[dict[str, Any]]) -> None:
    removed = record("REMOVE", case_image(), "OldImage")
    no_city = case_image()
    del no_city["cityId"]
    assert rt_publisher.handler({"Records": [removed, record("INSERT", no_city)]}, None) == {
        "batchItemFailures": []
    }
    (post,) = sent  # The case without a city has nowhere to publish.
    assert post["variables"]["input"]["removed"] is True


def volunteer_image(**extra: Any) -> dict[str, Any]:
    return {
        "PK": s("VOL#V1"),
        "SK": s("META"),
        "volunteerId": s("V1"),
        "cityId": s("patna"),
        "name": s("Aman"),
        "phoneEnc": s("secret"),
        "phoneHash": s("secret"),
        "active": {"BOOL": True},
        "onDuty": {"BOOL": True},
        "channel": s("sim"),
        "travelMode": s("WALKING"),
        "version": n(2),
        "lastPos": {"M": {"lat": n(25.6), "lng": n(85.1)}},
        "lastPosAt": s("2026-12-17T19:50:00Z"),
        "positionSource": s("test_pin"),
        "bag": {"M": {"blanket": n(2)}},
        **extra,
    }


def test_volunteer_and_shelter_changes(
    sent: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    shelter = {
        "PK": s("SHELTER#S1"),
        "SK": s("META"),
        "id": s("S1"),
        "cityId": s("patna"),
        "name": s("Danapur Women Night Shelter"),
        "type": s("WOMEN"),
        "capacity": n(12),
        "freeBeds": n(3),
        "bedsUpdatedAt": s("2026-12-17T19:00:00Z"),
        "location": {"M": {"lat": n(25.631), "lng": n(85.032)}},
        "caretakerParty": {"M": {"id": s("secret")}},
        "version": n(1),
        "active": {"BOOL": True},
    }
    monkeypatch.setattr(rt_publisher, "_now", lambda: NOW)
    records = [record("MODIFY", volunteer_image()), record("INSERT", shelter)]
    assert rt_publisher.handler({"Records": records}, None) == {"batchItemFailures": []}
    volunteer, place = (post["variables"]["input"] for post in sent)
    assert (
        volunteer["entity"] == "VOLUNTEER" and volunteer["id"] == "V1" and volunteer["version"] == 2
    )
    data = json.loads(volunteer["data"])
    assert data["status"] == "FREE" and data["channel"] == "WHATSAPP"
    assert data["positionSource"] == "TEST_PIN" and data["bag"] == [
        {"item": "blanket", "quantity": 2}
    ]
    assert place["entity"] == "SHELTER" and place["mode"] == "REAL"
    assert json.loads(place["data"]) == {
        "id": "S1",
        "name": "Danapur Women Night Shelter",
        "type": "WOMEN",
        "point": {"lat": 25.631, "lng": 85.032},
        "capacity": 12,
        "freeBeds": 3,
        "bedsUpdatedAt": "2026-12-17T19:00:00Z",
        "fresh": True,
        "openingHours": None,
        "active": True,
    }
    assert "secret" not in json.dumps(sent)


def test_volunteer_status_rules() -> None:
    plain = rt_publisher._plain(volunteer_image())
    assert rt_publisher._volunteer(plain, NOW)["status"] == "FREE"
    assert rt_publisher._volunteer({**plain, "activeCaseId": "C1"}, NOW)["status"] == "BUSY"
    assert (
        rt_publisher._volunteer({**plain, "lastPosAt": "2026-12-17T19:30:00Z"}, NOW)["status"]
        == "STALE"
    )
    assert rt_publisher._volunteer({**plain, "onDuty": False}, NOW)["status"] == "OFF_DUTY"


def test_failed_case_publish_is_reported_for_retry(
    sent: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rt_publisher, "urlopen", lambda *_a, **_k: io.BytesIO(b'{"errors":[{}]}'))
    event = {"Records": [record("MODIFY", case_image())]}
    assert rt_publisher.handler(event, None) == {"batchItemFailures": [{"itemIdentifier": "7"}]}


def test_test_bot_joins_every_requested_group(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []

    class Cognito:
        def __getattr__(self, name: str) -> Any:
            return lambda **kwargs: calls.append((name, kwargs))

    secrets = SimpleNamespace(get_secret_value=lambda **_k: {"SecretString": "pw"})
    clients = {"cognito-idp": Cognito(), "secretsmanager": secrets}
    monkeypatch.setattr(test_bot_bootstrap.boto3, "client", lambda name: clients[name])
    monkeypatch.setattr(test_bot_bootstrap, "urlopen", lambda *_a, **_k: io.BytesIO())
    event = {
        "RequestType": "Update",
        "ResourceProperties": {
            "UserPoolId": "pool",
            "SecretArn": "arn",
            "Groups": ["test-bot", "coordinator"],
        },
        "StackId": "st",
        "RequestId": "rq",
        "LogicalResourceId": "lg",
        "ResponseURL": "https://example.invalid/",
    }
    test_bot_bootstrap.handler(event, None)
    groups = [kw["GroupName"] for name, kw in calls if name == "admin_add_user_to_group"]
    assert groups == ["test-bot", "coordinator"]
