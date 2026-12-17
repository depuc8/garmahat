import io
import json
import re
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request

import boto3
import pytest
from botocore.credentials import Credentials

from garmahat.handlers import rt_publisher, sim_upload_url

AT = "2026-12-17T10:00:00Z"


def test_stream_publishes_with_sigv4_and_skips_other_records(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    monkeypatch.setenv("APPSYNC_URL", "https://example.invalid/graphql")
    credentials = Credentials("fake-key", "fake-secret", "fake-token")
    monkeypatch.setattr(
        rt_publisher,
        "get_session",
        lambda: SimpleNamespace(
            get_credentials=lambda: credentials,
        ),
    )
    sent: list[Request] = []

    def fake_post(request: Request, timeout: int) -> io.BytesIO:
        assert timeout > 0
        sent.append(request)
        return io.BytesIO(b'{"data":{"publishSimMessage":{"id":"msg"}}}')

    monkeypatch.setattr(rt_publisher, "urlopen", fake_post)
    message = {
        "eventName": "INSERT",
        "dynamodb": {
            "SequenceNumber": "23",
            "Keys": {"PK": {"S": "SIMPHONE#reporter"}, "SK": {"S": f"MSG#{AT}#msg"}},
            "NewImage": {
                "direction": {"S": "out"},
                "kind": {"S": "text"},
                "payload": {"M": {"text": {"S": "ack"}}},
            },
        },
    }
    other = {
        "eventName": "INSERT",
        "dynamodb": {
            "Keys": {
                "PK": {"S": "CASE#unrelated"},
                "SK": {"S": f"MSG#{AT}#msg"},
            }
        },
    }
    event = {"Records": [other, {**message, "eventName": "MODIFY"}, message]}
    assert rt_publisher.handler(event, None) == {"batchItemFailures": []}
    (request,) = sent
    assert request.get_method() == "POST"
    assert "/ap-south-1/appsync/aws4_request" in request.get_header("Authorization")
    posted = json.loads(request.data)
    assert "publishSimMessage" in posted["query"]
    assert posted["variables"]["input"] == {
        "phoneId": "reporter",
        "id": "msg",
        "at": AT,
        "direction": "out",
        "kind": "text",
        "payload": '{"text": "ack"}',
    }

    monkeypatch.setattr(
        rt_publisher,
        "urlopen",
        lambda *_args, **_kwargs: io.BytesIO(
            b'{"errors":[{"message":"unavailable"}]}',
        ),
    )
    assert rt_publisher.handler(event, None) == {"batchItemFailures": [{"itemIdentifier": "23"}]}


def upload_event(content_type: str, length: str = "42") -> dict[str, Any]:
    return {
        "arguments": {"phoneId": "fake-reporter", "kind": "media", "contentType": content_type},
        "request": {"headers": {"x-sim-content-length": length}},
    }


@pytest.mark.parametrize("content_type", ["audio/ogg", "image/jpeg", "image/png"])
def test_upload_presigns_type_and_length(
    monkeypatch: pytest.MonkeyPatch,
    content_type: str,
) -> None:
    monkeypatch.setenv("SIM_MEDIA_BUCKET", "sim-media-test")
    sdk_client = boto3.session.Session().client

    def local_client(service: str, **kwargs: Any) -> Any:
        return sdk_client(
            service,
            region_name="ap-south-1",
            endpoint_url="https://s3.example.invalid",
            aws_access_key_id="fake-key",
            aws_secret_access_key="fake-secret",
            **kwargs,
        )

    monkeypatch.setattr(sim_upload_url.boto3, "client", local_client)
    result = sim_upload_url.handler(upload_event(content_type), None)
    assert isinstance(result, dict)  # AWSJSON must not be pre-encoded (double-encoded in AppSync)
    assert re.fullmatch(r"sim-media/fake-reporter/[0-7][0-9A-HJKMNP-TV-Z]{25}", result["key"])
    url = urlsplit(result["url"])
    assert url.path.endswith("/" + result["key"])
    assert parse_qs(url.query)["X-Amz-SignedHeaders"] == ["content-length;content-type;host"]


@pytest.mark.parametrize(
    ("content_type", "length"),
    [
        ("text/plain", "42"),
        ("image/gif", "42"),
        ("audio/ogg", ""),
        ("image/png", "5242881"),
    ],
)
def test_upload_rejects_unsupported_type_and_invalid_length(content_type: str, length: str) -> None:
    with pytest.raises(ValueError):
        sim_upload_url.handler(upload_event(content_type, length), None)
