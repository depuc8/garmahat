import base64
import json
from collections.abc import Callable, Iterator
from uuid import uuid4

import boto3
import pytest
from botocore.client import BaseClient
from botocore.config import Config

from garmahat.adapters.dynamo import CaseRepository
from garmahat.handlers import report_api
from garmahat.testing.clock import FakeClock

pytestmark = pytest.mark.ddb
ORIGIN = "http://localhost:5173"
REPORT = {
    "location": {"lat": 25.6, "lng": 85.14, "accuracyM": 0, "source": "map_pin"},
    "clientRequestId": "request-1",
    "text": "Blanket needed",
    "phone": "+910000000001",
}

Request = Callable[..., dict]


@pytest.fixture
def api(
    ddb: BaseClient, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[Request, report_api.ReportApi]]:
    name = f"public-reports-{uuid4().hex}"
    ddb.create_table(
        TableName=name,
        BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[{"AttributeName": key, "AttributeType": "S"} for key in ("PK", "SK")],
        KeySchema=[
            {"AttributeName": "PK", "KeyType": "HASH"},
            {"AttributeName": "SK", "KeyType": "RANGE"},
        ],
    )
    client = {
        "region_name": "ap-south-1",
        "aws_access_key_id": "local",
        "aws_secret_access_key": "local",
    }
    table = boto3.resource("dynamodb", endpoint_url=ddb.meta.endpoint_url, **client).Table(name)
    s3 = boto3.client("s3", config=Config(signature_version="s3v4"), **client)
    service = report_api.ReportApi(
        table, CaseRepository(ddb, name, FakeClock()), s3, b"local-pepper"
    )
    monkeypatch.setattr(report_api, "resources", lambda: service)
    monkeypatch.setenv("REPORT_ORIGINS", f"https://main.example.test,{ORIGIN}")
    monkeypatch.setenv("REPORT_WHATSAPP_NUMBER", "910000000000")
    monkeypatch.setenv("QUARANTINE_BUCKET", "local-quarantine")
    monkeypatch.setenv("AUDIO_BUCKET", "local-audio")

    def request(
        method: str, resource: str, body: object = None, token: str = "", **headers: str
    ) -> dict:
        return report_api.handler(
            {
                "httpMethod": method,
                "resource": "/v1/" + resource,
                "body": json.dumps(body) if body is not None else None,
                "pathParameters": {"statusToken": token},
                "headers": {"Content-Type": "application/json", "Origin": ORIGIN, **headers},
                "requestContext": {"identity": {"sourceIp": "192.0.2.12"}},
            },
            None,
        )

    try:
        yield request, service
    finally:
        ddb.delete_table(TableName=name)


def test_lifecycle(api: tuple[Request, report_api.ReportApi]) -> None:
    call, service = api
    created = call("POST", "reports", {**REPORT, "language": "hi"})
    assert created["statusCode"] == 201
    assert created["headers"]["Access-Control-Allow-Origin"] == ORIGIN
    result = json.loads(created["body"])
    token = result["statusToken"]
    assert len(bytes.fromhex(token)) == 16
    assert result["whatsappLink"] == f"https://wa.me/910000000000?text=GM-0001%20{token}"
    rows = service.table.scan()["Items"]
    assert all(token not in str(row) and REPORT["phone"] not in str(row) for row in rows)
    party = next(row for row in rows if row["PK"].startswith("PARTY#"))
    assert party["channel"] == "web" and party["phoneHash"] == service.mac(REPORT["phone"])
    resource = "reports/{statusToken}"
    initial = call("GET", resource, token=token)
    assert json.loads(initial["body"]) == {"caseRef": "GM-0001", "stateLabel": "रिपोर्ट मिल गई"}
    answer = {"question": "How many?", "answer": "Two"}
    for _ in range(2):
        assert call("POST", resource + "/answers", answer, token)["statusCode"] == 204
    for _ in range(2):
        assert call("POST", resource + "/cancel", token=token)["statusCode"] == 204
    cid = service.read("WEBSTATUS#" + report_api.digest(token))["caseId"]
    case = service.repo.get(cid)
    assert (case.state, case.event_seq) == ("CANCELLED", 3)
    assert (
        json.loads(call("GET", resource, token=token)["body"])["stateLabel"] == "रिपोर्ट रद्द हो गई"
    )


def test_replay_and_late_cancel(api: tuple[Request, report_api.ReportApi]) -> None:
    call, service = api
    first = call("POST", "reports", REPORT)
    assert call("POST", "reports", REPORT) == first
    assert call("POST", "reports", {**REPORT, "text": "changed"})["statusCode"] == 409
    assert service.read("COUNTER#caseRef")["seq"] == 1
    service.repo.clock.sleep(600)
    token = json.loads(first["body"])["statusToken"]
    assert call("POST", "reports/{statusToken}/cancel", token=token)["statusCode"] == 409


def test_validation_and_limit(api: tuple[Request, report_api.ReportApi]) -> None:
    call, service = api
    for _ in range(report_api.LIMIT):
        assert call("POST", "reports", {"location": {"lat": 100}})["statusCode"] == 400
    assert call("POST", "reports", REPORT, **{"X-Forwarded-For": "192.0.2.13"})["statusCode"] == 429
    counter = next(row for row in service.table.scan()["Items"] if row["PK"].startswith("WEBRATE#"))
    assert (
        counter["hits"] == report_api.LIMIT
        and counter["ttl"] > service.repo.clock.now().timestamp()
    )
    service.repo.clock.sleep(60)
    assert call("POST", "reports", REPORT)["statusCode"] == 201


def test_upload_and_preflight(api: tuple[Request, report_api.ReportApi]) -> None:
    call, _ = api
    request = {"kind": "image", "contentType": "image/jpeg", "sizeBytes": 1000}
    response = call("POST", "uploads", request)
    assert response["statusCode"] == 200
    post = json.loads(response["body"])
    assert "local-quarantine" in post["url"] and post["key"].startswith("web/")
    policy = json.loads(base64.b64decode(post["fields"]["policy"]))
    assert {"Content-Type": "image/jpeg"} in policy["conditions"]
    assert ["content-length-range", 1, 1000] in policy["conditions"]
    assert {"key": post["key"]} in policy["conditions"]
    assert (
        call("POST", "uploads", {**request, "sizeBytes": report_api.MAX_BYTES + 1})["statusCode"]
        == 400
    )
    assert call("POST", "uploads", {**request, "contentType": "text/html"})["statusCode"] == 400
    preflight = {"Access-Control-Request-Method": "POST"}
    assert call("OPTIONS", "uploads", **preflight)["statusCode"] == 204
    assert (
        call("OPTIONS", "uploads", Origin="https://unlisted.example.test", **preflight)[
            "statusCode"
        ]
        == 403
    )
