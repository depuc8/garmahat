"""Staff-only case evidence links. The resolver passes only the parent case ID."""

import json
import os
import re
from decimal import Decimal
from urllib.parse import quote

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from garmahat.adapters.dynamo import CaseRepository
from garmahat.handlers.media_processor import output_key
from garmahat.redact import redact
from garmahat.services.workflow import repository

# Generated prose and model errors may repeat the input verbatim.
TRIAGE_TEXT_FIELDS = {
    "raw_output",
    "summary_en",
    "summary_local",
    "landmark_text",
    "follow_up_question",
    "rationale",
    "errors",
    "vulnerability_basis",
    "reason",
}


def _triage_evidence(value: object) -> object:
    if isinstance(value, dict):
        return {
            key: _triage_evidence(item)
            for key, item in value.items()
            if key not in TRIAGE_TEXT_FIELDS
        }
    if isinstance(value, list):
        return [_triage_evidence(item) for item in value]
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


def _jsurl_string(value: str) -> str:
    # JSURL escapes string contents before the console escapes the fragment.
    return "'" + quote(value, safe="_-.").replace("~", "%7E").replace("%", "*")


def logs_insights_url(region: str, case_id: str, log_groups: list[str]) -> str:
    query = (
        "fields @timestamp, @message, @log\n"
        f'| filter caseId = "{case_id}" or case_id = "{case_id}" '
        f"or @message like /caseId={case_id}([ ,]|$)/\n"
        "| sort @timestamp desc\n| limit 200"
    )
    sources = "~".join(_jsurl_string(group) for group in log_groups)
    detail = (
        "~(end~0~start~-86400~timeType~'RELATIVE~unit~'seconds"
        f"~editorString~{_jsurl_string(query)}~source~(~{sources}))"
    )
    fragment = quote("?queryDetail=" + quote(detail, safe=""), safe="").replace("%", "$")
    return f"https://{region}.console.aws.amazon.com/cloudwatch/home?region={region}#logsV2:logs-insights{fragment}"


def execution_arn(case_id: str, epoch: int) -> str | None:
    machine = os.environ["CASE_WORKFLOW_ARN"]
    arn = machine.replace(":stateMachine:", ":execution:", 1) + f":{case_id}-{epoch}"
    client = boto3.client("stepfunctions")
    try:
        client.describe_execution(executionArn=arn)
    except client.exceptions.ExecutionDoesNotExist:
        return None
    return arn


def transcript_url(repo: CaseRepository, case_id: str) -> str | None:
    reports = list(repo.query(f"CASE#{case_id}", "REPORT#"))
    if not reports:
        return None
    client = boto3.client("s3", config=Config(signature_version="s3v4"))
    for report in reversed(reports):
        params = {
            "Bucket": os.environ["MEDIA_BUCKET"],
            "Key": output_key(f"{case_id}-{report['reportId']}"),
        }
        try:
            client.head_object(**params)
        except ClientError as exc:
            # S3 returns 403 for a missing key when the caller lacks ListBucket.
            if exc.response["Error"]["Code"] in {"403", "404", "NotFound"}:
                continue
            raise
        return client.generate_presigned_url("get_object", Params=params, ExpiresIn=300)
    return None


def handler(event: dict, context: object) -> dict[str, str | None] | None:
    case_id = event["caseId"]
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", case_id):
        return None
    repo = repository()
    if not (meta := repo.read(case_id)):
        return None
    version = meta.get("triageVersion")
    record = repo.read(case_id, f"TRIAGE#{version}").get("record") if version else None
    arn = execution_arn(case_id, int(meta["dispatchEpoch"])) if meta.get("dispatchEpoch") else None
    region = os.environ["AWS_REGION"]
    return {
        "executionArn": arn,
        "executionConsoleUrl": (
            f"https://{region}.console.aws.amazon.com/states/home?region={region}"
            f"#/v2/executions/details/{arn}"
            if arn
            else None
        ),
        "logsInsightsUrl": logs_insights_url(
            region, case_id, os.environ["CASE_LOG_GROUPS"].split(",")
        ),
        "triageRecord": json.dumps(redact(_triage_evidence(record))) if record else None,
        "transcriptUrl": transcript_url(repo, case_id),
    }
