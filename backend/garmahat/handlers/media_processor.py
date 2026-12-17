"""Start and collect one batch job. Step Functions owns polling."""

import json
import os
import re
from contextlib import closing
from datetime import datetime
from time import time

import boto3
from botocore.client import BaseClient
from botocore.exceptions import ClientError

from garmahat.adapters.channel import ChannelAdapter
from garmahat.adapters.dynamo import CaseRepository, encode
from garmahat.adapters.eum_social import EumSocialAdapter
from garmahat.adapters.sim import SimAdapter
from garmahat.domain.case_transitions import UNASSIGNED
from garmahat.domain.entities import Case
from garmahat.services import caretaker
from garmahat.services.intake import PHONE
from garmahat.services.workflow import repository


def output_key(job: str) -> str:
    return f"text/transcribe/{job}.json"


def start(
    adapter: ChannelAdapter, transcribe: BaseClient, bucket: str, key_arn: str, report: dict
) -> str:
    cid, rid = report["caseId"], report["reportId"]
    job = f"{cid}-{rid}"
    key = adapter.fetch_media(report["media"]["channel_media_id"], f"media/{cid}/{rid}/audio")
    try:
        transcribe.start_transcription_job(
            TranscriptionJobName=job,
            Media={"MediaFileUri": f"s3://{bucket}/{key}"},
            IdentifyMultipleLanguages=True,
            LanguageOptions=["hi-IN", "en-IN"],
            OutputBucketName=bucket,
            OutputKey=output_key(job),
            OutputEncryptionKMSKeyId=key_arn,
        )
    except transcribe.exceptions.ConflictException:
        pass
    return job


def transcript(results: dict) -> tuple[str, bool]:
    """Keep complete words within the first 120 seconds and their punctuation."""
    words = []
    cut = False
    for item in results["items"]:
        if item["type"] == "pronunciation":
            if float(item["end_time"]) > 120:
                cut = True
                break
            words.append(item["alternatives"][0]["content"])
        elif item["type"] == "punctuation" and words:
            words[-1] += item["alternatives"][0]["content"]
    text = " ".join(words) if cut else results["transcripts"][0]["transcript"]
    return PHONE.sub("[phone]", text).strip(), cut


def collect(
    repo: CaseRepository,
    s3: BaseClient,
    bucket: str,
    case: Case | None,
    report: dict,
    *,
    completed: bool,
) -> None:
    if "transcriptStatus" in report:
        return
    cid, rid = report["caseId"], report["reportId"]
    text, cut = "", False
    if completed:
        try:
            response = s3.get_object(Bucket=bucket, Key=output_key(f"{cid}-{rid}"))
            with closing(response["Body"]) as body:
                text, cut = transcript(json.load(body)["results"])
        except ClientError as exc:
            if exc.response["Error"]["Code"] not in ("NoSuchKey", "404", "AccessDenied"):
                raise
        except (ValueError, KeyError, IndexError, TypeError):
            pass  # Malformed output needs the same review as missing output.
    if case is None:
        site = repo.read_item("SHELTER#" + report["shelterId"])
        party = site.get("caretakerParty", {})
        if party.get("id") == report["caretakerId"] and party.get("channel") == report["channel"]:
            caretaker.reply(
                repo,
                boto3.resource("dynamodb").Table(repo.table),
                site,
                rid,
                text,
                datetime.fromisoformat(report["sentAt"]),
                "voice",
            )
        return
    changes = {"state": case.state}
    if not text:
        changes["flags"] = sorted({*case.flags, "NEEDS_REVIEW"})
    write = {
        "TableName": repo.table,
        "Key": encode({"PK": f"REPORT#{rid}", "SK": "META"}),
        "ConditionExpression": "caseId = :cid AND attribute_not_exists(transcriptStatus)",
        "UpdateExpression": "SET #text = :text, transcriptStatus = :status, transcriptCut = :cut",
        "ExpressionAttributeNames": {"#text": "text"},
        "ExpressionAttributeValues": encode(
            {
                ":cid": cid,
                ":text": text,
                ":status": "complete" if text else "unavailable",
                ":cut": cut,
            }
        ),
    }
    repo.commit(repo.update(case, changes), {"Update": write})


def handler(event: dict, context: object) -> dict | None:
    try:
        repo = repository()
        cid, rid = event["caseId"], event["reportId"]
        case = None if event["epoch"] == 0 and cid == "beds-" + rid else repo.get(cid)
        if case and (case.dispatch_epoch != event["epoch"] or case.state not in UNASSIGNED):
            return {"skip": True}
        report = repo.read_item(f"REPORT#{rid}")
        if report.get("caseId") != cid or report.get("kind") != "audio":
            raise ValueError("Invalid audio report")
        s3 = boto3.client("s3")
        bucket = os.environ["MEDIA_BUCKET"]
        if event["operation"] == "collect":
            collect(repo, s3, bucket, case, report, completed=event["completed"])
            return None
        if "transcriptStatus" in report:
            return {"skip": True}
        if report["channel"] == "sim":
            adapter: ChannelAdapter = SimAdapter(None, s3, os.environ["SIM_MEDIA_BUCKET"], bucket)
        else:
            origin = os.environ["WHATSAPP_ORIGIN"]
            if not re.fullmatch(r"phone-number-id-[A-Za-z0-9]+", origin):
                raise ValueError("Missing WhatsApp origin ID")
            adapter = EumSocialAdapter(boto3.client("socialmessaging"), origin, "", bucket, s3=s3)
        job = start(adapter, boto3.client("transcribe"), bucket, os.environ["DATA_KEY_ARN"], report)
        return {"skip": False, "job": job, "deadline": int(time() * 1000) + 90_000}
    except Exception:  # noqa: BLE001 - suppress provider errors and report data
        raise RuntimeError("Media processing failed") from None
