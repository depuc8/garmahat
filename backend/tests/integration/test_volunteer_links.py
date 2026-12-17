import hmac
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs
from uuid import uuid4

import pytest
from boto3.dynamodb.types import TypeDeserializer
from botocore.client import BaseClient
from botocore.exceptions import ClientError

from garmahat.adapters.dynamo import encode
from garmahat.handlers import auth_triggers
from garmahat.services import volunteer_links
from garmahat.services.volunteer_links import issue_link, token_hash
from garmahat.testing.clock import FakeClock

pytestmark = pytest.mark.ddb

START = datetime(2026, 12, 17, 20, 0, tzinfo=UTC)
VOL = "01JFQ8Z6K3M9T5V7X2B4N6R8W0"
OTHER = "01JFQ8Z6K3M9T5V7X2B4N6R8W1"
COORD = {"username": "test-bot", "claims": {"custom:cities": "patna"}, "groups": ["coordinator"]}


class FakeCognito:
    def __init__(self) -> None:
        self.users: set[str] = set()
        self.calls: list[tuple[str, dict]] = []

    def admin_create_user(self, **kw: Any) -> None:
        self.calls.append(("create", kw))
        if kw["Username"] in self.users:
            raise ClientError({"Error": {"Code": "UsernameExistsException"}}, "AdminCreateUser")
        self.users.add(kw["Username"])

    def admin_set_user_password(self, **kw: Any) -> None:
        self.calls.append(("password", kw))

    def admin_add_user_to_group(self, **kw: Any) -> None:
        self.calls.append(("group", kw))


@pytest.fixture
def table(ddb: BaseClient) -> Iterator[str]:
    name = f"auth-{uuid4().hex}"
    ddb.create_table(
        TableName=name,
        AttributeDefinitions=[
            {"AttributeName": "PK", "AttributeType": "S"},
            {"AttributeName": "SK", "AttributeType": "S"},
        ],
        KeySchema=[
            {"AttributeName": "PK", "KeyType": "HASH"},
            {"AttributeName": "SK", "KeyType": "RANGE"},
        ],
        BillingMode="PAY_PER_REQUEST",
    )
    for vid, city in ((VOL, "patna"), (OTHER, "gaya")):
        ddb.put_item(
            TableName=name,
            Item=encode({"PK": f"VOL#{vid}", "SK": "META", "cityId": city, "name": "Test"}),
        )
    try:
        yield name
    finally:
        ddb.delete_table(TableName=name)


def issue(ddb: BaseClient, table: str, cognito: FakeCognito, clock: FakeClock, **kw: Any) -> dict:
    event = {"identity": COORD, "arguments": {"volunteerId": VOL}} | kw
    return issue_link(
        event, ddb=ddb, cognito=cognito, clock=clock, table=table,
        pool_id="pool", base_url="https://app.example/v/",
    )  # fmt: skip


def parts(url: str) -> tuple[str, str]:
    base, fragment = url.split("#")
    assert base == "https://app.example/v/"
    q = parse_qs(fragment)
    return q["u"][0], q["t"][0]


def items(ddb: BaseClient, table: str, prefix: str) -> list[dict]:
    scan = ddb.scan(TableName=table, ConsistentRead=True)["Items"]
    return [
        {k: TypeDeserializer().deserialize(v) for k, v in i.items()}
        for i in scan
        if i["PK"]["S"].startswith(prefix)
    ]


def trigger(ddb: BaseClient, table: str, clock: FakeClock, answer: Any, user: str = VOL) -> bool:
    event = {"userName": user, "request": {"challengeAnswer": answer}, "response": {}}
    auth_triggers.verify(event, ddb, table, clock)
    return event["response"]["answerCorrect"]


def test_issue_stores_hash_only_and_audits(ddb: BaseClient, table: str) -> None:
    clock = FakeClock(START)
    result = issue(ddb, table, FakeCognito(), clock)
    vid, token = parts(result["url"])
    assert vid == VOL and result["volunteerId"] == VOL
    assert len(token) >= 43  # 32 random bytes, urlsafe base64
    assert result["expiresAt"] == "2026-12-17T20:15:00Z"
    [link] = items(ddb, table, "AUTH#")
    assert link["PK"] == f"AUTH#{token_hash(token)}"
    assert link["volunteerId"] == VOL and link["ttl"] == int(START.timestamp()) + 900
    [audit] = items(ddb, table, "AUDIT#")
    assert audit["actor"] == "test-bot" and audit["target"] == f"VOL#{VOL}"
    for stored in items(ddb, table, "AUTH#") + items(ddb, table, "AUDIT#"):
        assert token not in repr(stored)


def test_cognito_user_created_once_and_grouped(ddb: BaseClient, table: str) -> None:
    cognito, clock = FakeCognito(), FakeClock(START)
    issue(ddb, table, cognito, clock)
    issue(ddb, table, cognito, clock)
    assert [c for c, _ in cognito.calls].count("password") == 1
    created = [kw for c, kw in cognito.calls if c == "create"]
    assert all(kw["Username"] == VOL and kw["MessageAction"] == "SUPPRESS" for kw in created)
    assert all(kw["GroupName"] == "volunteer" for c, kw in cognito.calls if c == "group")
    assert len(cognito.users) == 1


def test_city_check(ddb: BaseClient, table: str) -> None:
    other_city = {"arguments": {"volunteerId": OTHER}}
    with pytest.raises(ValueError, match="Volunteer not found"):
        issue(ddb, table, FakeCognito(), FakeClock(START), **other_city)
    with pytest.raises(ValueError, match="Volunteer not found"):
        issue(ddb, table, FakeCognito(), FakeClock(START), arguments={"volunteerId": "nope"})
    admin = {"username": "boss", "claims": {}, "groups": ["admin"]}
    assert issue(ddb, table, FakeCognito(), FakeClock(START), identity=admin, **other_city)
    nobody = {"username": "x", "claims": {}, "groups": ["coordinator"]}
    with pytest.raises(ValueError, match="Volunteer not found"):
        issue(ddb, table, FakeCognito(), FakeClock(START), identity=nobody)
    assert items(ddb, table, "AUTH#") == items(ddb, table, "AUTH#")[:1]  # only the admin's link


def test_default_city_applies_only_without_claim(ddb: BaseClient, table: str) -> None:
    event = {"identity": {"username": "c", "claims": {}}, "arguments": {"volunteerId": VOL}}
    kw = {"ddb": ddb, "cognito": FakeCognito(), "clock": FakeClock(START), "table": table}
    kw |= {"pool_id": "p", "base_url": "u/"}
    with pytest.raises(ValueError):
        issue_link(event, **kw)
    assert issue_link(event, default_cities="patna", **kw)["volunteerId"] == VOL


def test_valid_token_succeeds_once(ddb: BaseClient, table: str) -> None:
    clock = FakeClock(START)
    _, token = parts(issue(ddb, table, FakeCognito(), clock)["url"])
    clock.advance(60)
    assert trigger(ddb, table, clock, token) is True
    assert items(ddb, table, "AUTH#") == []
    assert trigger(ddb, table, clock, token) is False  # reuse


def test_wrong_expired_and_foreign_tokens_fail(ddb: BaseClient, table: str) -> None:
    clock = FakeClock(START)
    _, token = parts(issue(ddb, table, FakeCognito(), clock)["url"])
    assert trigger(ddb, table, clock, "not-the-token") is False
    assert trigger(ddb, table, clock, token, user=OTHER) is False  # bound to its volunteer
    assert trigger(ddb, table, clock, None) is False
    assert trigger(ddb, table, clock, "") is False
    assert len(items(ddb, table, "AUTH#")) == 1  # failures do not consume the token
    clock.advance(15 * 60 + 1)  # DynamoDB TTL has not removed it, but it is expired
    assert len(items(ddb, table, "AUTH#")) == 1
    assert trigger(ddb, table, clock, token) is False


def test_verify_uses_constant_time_compare(
    ddb: BaseClient, table: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = FakeClock(START)
    _, token = parts(issue(ddb, table, FakeCognito(), clock)["url"])
    seen: list[tuple[str, str]] = []
    real = hmac.compare_digest

    def spy(a: str, b: str) -> bool:
        seen.append((a, b))
        return real(a, b)

    monkeypatch.setattr(volunteer_links.hmac, "compare_digest", spy)
    assert trigger(ddb, table, clock, token) is True
    assert (f"AUTH#{token_hash(token)}", f"AUTH#{token_hash(token)}") in seen
    assert (VOL, VOL) in seen


def test_define_and_create_challenges() -> None:
    def define(session: list[dict]) -> dict:
        event = {"request": {"session": session}, "response": {}}
        auth_triggers.define(event)
        return event["response"]

    first = define([])
    assert first == {
        "issueTokens": False, "failAuthentication": False, "challengeName": "CUSTOM_CHALLENGE",
    }  # fmt: skip
    ok = define([{"challengeName": "CUSTOM_CHALLENGE", "challengeResult": True}])
    assert ok["issueTokens"] is True and ok["failAuthentication"] is False
    bad = define([{"challengeName": "CUSTOM_CHALLENGE", "challengeResult": False}])
    assert bad["issueTokens"] is False and bad["failAuthentication"] is True
    created = {"request": {}, "response": {}}
    auth_triggers.create(created)
    assert created["response"]["publicChallengeParameters"] == {"kind": "volunteer_link"}


def test_handler_dispatch_rejects_unknown_source() -> None:
    with pytest.raises(ValueError):
        auth_triggers.handler({"triggerSource": "PreSignUp_SignUp"}, None)
