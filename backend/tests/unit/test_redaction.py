import io
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from garmahat.handlers import media_processor, report_api, sim_inject, wa_inbound, workflow
from garmahat.redact import RedactingFilter, install, redact
from garmahat.services import intake, workflow_intake
from garmahat.testing.clock import FakeClock

PHONE = "+91 00000 00012"
RAW_PHONES = (PHONE, "+910000000012", "910000000012", "0000000012", "910000000001", "0000000001")
SIM_TEXT = "Someone at the east gate needs socks."
TRANSCRIPT = "The person is not breathing, near the east gate."
FIXTURES = Path(__file__).parents[1] / "fixtures/eum"


@pytest.mark.parametrize("number", [*RAW_PHONES, "+९१ ००००० ०००१२", "91-00000-00012"])
def test_redact_phone(number: str) -> None:
    masked = (
        "+91•••••••••" if len([char for char in number if char.isdecimal()]) == 12 else "••••••••"
    )
    suffix = "01" if number.endswith("01") else "12"
    assert redact(f"contact {number}, please") == f"contact {masked}{suffix}, please"


def test_redact_recursive_fields_and_email() -> None:
    sensitive = (
        "phone",
        "phoneEnc",
        "from",
        "to",
        "wa_id",
        "text",
        "body",
        "transcript",
        "caption",
        "password",
        "token",
        "link",
        "url",
    )
    private = dict.fromkeys(sensitive, "private fixture")
    value = {"records": [private, {"contact": "Email test@example.invalid", "count": 3}]}
    assert redact(value) == {
        "records": [
            dict.fromkeys(sensitive, "[redacted]"),
            {"contact": "Email [redacted]", "count": 3},
        ]
    }
    assert private["phone"] == "private fixture"


@pytest.fixture
def capture(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    root = logging.getLogger()
    assert any(isinstance(item, RedactingFilter) for item in root.filters)
    install()
    install()
    assert sum(isinstance(item, RedactingFilter) for item in caplog.handler.filters) == 1
    caplog.set_level(logging.INFO)
    return caplog


def test_logging_formats_and_extras(capture: pytest.LogCaptureFixture) -> None:
    record = json.loads((FIXTURES / "text.json").read_text())
    log = logging.getLogger("garmahat.handlers.wa_inbound")
    log.info({"event": record, "phone": PHONE})
    log.info("input %s %s", json.dumps(record), PHONE)
    log.info("reply %(text)s", {"text": SIM_TEXT}, extra={"payload": {"transcript": TRANSCRIPT}})
    log.info("numeric phone %d", int("910000000012"))
    assert len(capture.records) == 4
    assert "sqs-text" in capture.text
    assert capture.records[2].payload == {"transcript": "[redacted]"}
    assert capture.text.count("+91•••••••••12") == 2
    assert all(value not in capture.text for value in (*RAW_PHONES, "Help", SIM_TEXT, TRANSCRIPT))


def test_inbound_and_voice_handler_logs(
    monkeypatch: pytest.MonkeyPatch, capture: pytest.LogCaptureFixture
) -> None:
    table, sns, repo, s3 = Mock(), Mock(), Mock(), Mock()
    table.get_item.return_value = {"Item": {"role": "reporter", "number": PHONE}}
    repo.clock = FakeClock()
    case = {
        "PK": "CASE#case",
        "caseId": "case",
        "shortRef": "REF",
        "createdAt": repo.clock.now(),
        "mode": "drill",
    }
    repo.read.return_value = case
    # Use a real Case model for media and medical updates.
    from garmahat.domain.entities import Case

    repo.get.return_value = Case.model_validate(case)
    monkeypatch.setattr(wa_inbound, "_resources", lambda: (table, b"fixture", repo))
    monkeypatch.setattr(wa_inbound, "deliver_once", lambda _table, _key, callback: callback())
    monkeypatch.setattr(
        sim_inject.boto3, "resource", lambda _: SimpleNamespace(Table=lambda _: table)
    )
    monkeypatch.setattr(
        sim_inject.boto3,
        "client",
        {"sns": sns, "s3": s3, "dynamodb": Mock(), "secretsmanager": Mock()}.get,
    )
    monkeypatch.setenv("TABLE_NAME", "fixture")
    monkeypatch.setenv("INBOUND_TOPIC_ARN", "fixture")
    monkeypatch.setenv("REPORT_WHATSAPP_NUMBER", "910000000000")
    monkeypatch.setenv("PEPPER_ARN", "fixture")
    monkeypatch.setenv("MEDIA_BUCKET", "fixture")
    monkeypatch.setenv("SIM_MEDIA_BUCKET", "fixture")

    resolve = Mock(return_value=(SimpleNamespace(role="volunteer", channel="sim"), None))
    monkeypatch.setattr(intake.parties, "resolve", resolve)

    def inject(**data: str) -> dict:
        return sim_inject.handler(
            {
                "arguments": {
                    "input": {
                        "phoneId": "reporter",
                        "clientRequestId": data["kind"],
                        **data,
                    }
                }
            },
            None,
        )

    inject(kind="text", text=SIM_TEXT)
    sim_record = {
        "messageId": "sqs-sim",
        "body": json.dumps({"Message": sns.publish.call_args.kwargs["Message"]}),
    }
    records = [json.loads((FIXTURES / f"{kind}.json").read_text()) for kind in ("text", "image")]
    assert wa_inbound.handler({"Records": [*records, sim_record]}, None) == {
        "batchItemFailures": []
    }
    assert [call.args[2].text for call in resolve.call_args_list] == ["Help", SIM_TEXT]
    inject(kind="image", mimeType="image/png", mediaKey="sim-media/reporter/image")
    s3.delete_object.assert_called_once()

    audio = {"reportId": "audio", "caseId": "case", "kind": "audio"}
    repo.read_item.return_value = audio
    monkeypatch.setattr(media_processor, "repository", lambda: repo)
    s3.get_object.return_value = {
        "Body": io.BytesIO(
            json.dumps(
                {
                    "results": {"items": [], "transcripts": [{"transcript": TRANSCRIPT}]},
                }
            ).encode()
        )
    }
    ids = {"caseId": "case", "epoch": 1}
    media_processor.handler(
        ids | {"reportId": "audio", "operation": "collect", "completed": True}, None
    )
    stored = repo.commit.call_args.args[1]["Update"]["ExpressionAttributeValues"][":text"]["S"]
    assert stored == TRANSCRIPT

    repo.query.return_value = [{"reportId": "audio"}]
    repo.read_item.return_value = audio | {"text": stored}
    monkeypatch.setattr(workflow, "repository", lambda: repo)
    monkeypatch.setattr(workflow_intake, "score_inputs", lambda *_: (Mock(), None))
    monkeypatch.setattr(workflow_intake, "settings", lambda *_: SimpleNamespace(items=[]))
    triage = Mock()
    monkeypatch.setattr(workflow_intake, "TriageService", triage)
    workflow.handler(ids | {"action": "TRIAGE", "seen": 1}, None)
    triage.return_value.run.assert_called_once()

    # A request uses the real resource bootstrap, with SDK calls isolated to fakes.
    report_api.resources.cache_clear()
    monkeypatch.setattr(report_api, "ReportApi", Mock())
    monkeypatch.setattr(
        report_api,
        "boto3",
        SimpleNamespace(
            resource=lambda _: SimpleNamespace(Table=lambda _: table),
            client=lambda *_, **__: Mock(get_secret_value=lambda **_: {"SecretString": "fixture"}),
        ),
    )
    try:
        assert (
            report_api.handler({"httpMethod": "GET", "resource": "/unknown"}, None)["statusCode"]
            == 404
        )
    finally:
        report_api.resources.cache_clear()

    assert capture.text.count("media.image_discarded") == 2
    assert "triage.red_flag" in capture.text
    assert "AI: stub" in capture.text
    assert "Simulated phone" in capture.text
    assert all(value not in capture.text for value in (*RAW_PHONES, "Help", SIM_TEXT, TRANSCRIPT))
