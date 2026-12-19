import json
from decimal import Decimal
from urllib.parse import parse_qs, unquote, urlsplit

import boto3
import pytest
from botocore.config import Config
from botocore.stub import Stubber

from garmahat.adapters.dynamo import CaseRepository
from garmahat.handlers import case_trace

pytestmark = pytest.mark.ddb

REGION = "ap-south-1"
MACHINE = f"arn:aws:states:{REGION}:123456789012:stateMachine:CoreCase"
BUCKET = "trace-test-media"
LOG_GROUPS = ["/aws/lambda/Core-Worker", "/aws/lambda/Api-Offers"]


@pytest.fixture
def clients(world, monkeypatch):
    aws = boto3.Session(aws_access_key_id="fake", aws_secret_access_key="fake", region_name=REGION)
    states = aws.client("stepfunctions")
    s3 = aws.client("s3", config=Config(signature_version="s3v4"))
    monkeypatch.setattr(
        case_trace, "repository", lambda: CaseRepository(world.client, world.table, world.clock)
    )
    monkeypatch.setattr(
        case_trace.boto3,
        "client",
        lambda service, **kwargs: {"stepfunctions": states, "s3": s3}[service],
    )
    monkeypatch.setenv("AWS_REGION", REGION)
    monkeypatch.setenv("CASE_WORKFLOW_ARN", MACHINE)
    monkeypatch.setenv("CASE_LOG_GROUPS", ",".join(LOG_GROUPS))
    monkeypatch.setenv("MEDIA_BUCKET", BUCKET)
    with Stubber(states) as states_stub, Stubber(s3) as s3_stub:
        yield states_stub, s3_stub
        states_stub.assert_no_pending_responses()
        s3_stub.assert_no_pending_responses()


def test_case_trace_links_and_latest_triage(world, clients):
    states, s3 = clients
    cid = world.case(epoch=2, triageVersion=10)
    rid = "voice-report"
    phone, text = "+91 00000 01234", "Example words from the recording"
    world.put(PK=f"CASE#{cid}", SK="TRIAGE#9", record={"engine": "agent"})
    world.put(
        PK=f"CASE#{cid}",
        SK="TRIAGE#10",
        record={
            "engine": "stub",
            "raw_output": text,
            "output": {"summary_local": text, "confidence": Decimal("0.8")},
            "model_id": f"stub {phone}",
            "transcript": text,
        },
    )
    world.put(PK=f"CASE#{cid}", SK=f"REPORT#2026-12-19T00:00:00Z#{rid}", reportId=rid)
    world.put(PK="REPORT#" + rid, SK="META", text=text, phone=phone)
    arn = f"arn:aws:states:{REGION}:123456789012:execution:CoreCase:{cid}-2"
    states.add_response(
        "describe_execution",
        {
            "executionArn": arn,
            "stateMachineArn": MACHINE,
            "status": "RUNNING",
            "startDate": world.clock.now(),
        },
        {"executionArn": arn},
    )
    key = f"text/transcribe/{cid}-{rid}.json"
    s3.add_response("head_object", {}, {"Bucket": BUCKET, "Key": key})

    trace = case_trace.handler({"caseId": cid}, None)

    assert set(trace) == {
        "executionArn",
        "executionConsoleUrl",
        "logsInsightsUrl",
        "triageRecord",
        "transcriptUrl",
    }
    assert trace["executionArn"] == arn
    execution = urlsplit(trace["executionConsoleUrl"])
    assert (execution.scheme, execution.netloc, execution.path) == (
        "https",
        f"{REGION}.console.aws.amazon.com",
        "/states/home",
    )
    assert parse_qs(execution.query) == {"region": [REGION]}
    assert execution.fragment == f"/v2/executions/details/{arn}"
    logs = urlsplit(trace["logsInsightsUrl"])
    assert (logs.scheme, logs.netloc, logs.path) == (
        "https",
        f"{REGION}.console.aws.amazon.com",
        "/cloudwatch/home",
    )
    assert parse_qs(logs.query) == {"region": [REGION]}
    prefix = "logsV2:logs-insights$3FqueryDetail$3D"
    assert logs.fragment.startswith(prefix)
    detail = unquote(unquote(logs.fragment.removeprefix(prefix).replace("$", "%")))
    assert detail.startswith("~(end~0~start~-86400~timeType~'RELATIVE")
    editor, sources = detail.split("~editorString~'", 1)[1].split("~source~(~'", 1)
    assert f'filter caseId = "{cid}"' in unquote(editor.replace("*", "%"))
    assert [unquote(group.replace("*", "%")) for group in sources[:-2].split("~'")] == LOG_GROUPS

    triage = json.loads(trace["triageRecord"])
    assert triage["engine"] == "stub"
    assert triage["output"] == {"confidence": 0.8}
    assert phone not in str(trace)
    assert text not in str(trace)
    transcript = urlsplit(trace["transcriptUrl"])
    assert transcript.path.endswith("/" + key)
    assert parse_qs(transcript.query)["X-Amz-Expires"] == ["300"]


@pytest.mark.parametrize("has_text_report", [False, True])
def test_case_trace_without_execution_or_transcript(world, clients, has_text_report):
    states, s3 = clients
    cid = world.case()
    states.add_client_error(
        "describe_execution",
        service_error_code="ExecutionDoesNotExist",
        expected_params={
            "executionArn": f"{MACHINE.replace(':stateMachine:', ':execution:')}:{cid}-1"
        },
    )
    if has_text_report:
        world.put(PK=f"CASE#{cid}", SK="REPORT#2026-12-19T00:00:00Z#text", reportId="text")
        s3.add_client_error(
            "head_object",
            service_error_code="403",
            expected_params={"Bucket": BUCKET, "Key": f"text/transcribe/{cid}-text.json"},
        )

    trace = case_trace.handler({"caseId": cid}, None)
    assert trace["executionArn"] is None
    assert trace["executionConsoleUrl"] is None
    assert trace["triageRecord"] is None
    assert trace["transcriptUrl"] is None
