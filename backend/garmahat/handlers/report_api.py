"""Public report REST routes. The proxy never logs request data."""

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
from functools import cache
from typing import Any
from urllib.parse import quote

import boto3
from botocore.client import BaseClient
from botocore.config import Config
from botocore.exceptions import ClientError
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from ulid import ULID

from garmahat.adapters.channel import PartyRef
from garmahat.adapters.dynamo import CaseRepository, ConditionFailed
from garmahat.contracts import EventEnvelope, InboundMessage
from garmahat.domain.case_transitions import OPEN, can_transition
from garmahat.domain.entities import Case
from garmahat.services import intake, parties
from garmahat.services.case import CaseService, stamp
from garmahat.services.messenger import CATALOGUE
from garmahat.testing.clock import SystemClock

LIMIT = 30  # requests per source IP per minute, including status polls
MAX_BYTES = 5 * 1024 * 1024
TYPES = {
    "audio": {
        "audio/webm": "webm",
        "audio/ogg": "ogg",
        "audio/mpeg": "mp3",
        "audio/mp4": "m4a",
        "audio/wav": "wav",
    },
    "image": {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"},
}


class Body(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)


class Upload(Body):
    kind: str
    contentType: str
    sizeBytes: int = Field(ge=1, le=MAX_BYTES)


class Pin(Body):
    lat: float = Field(ge=25.52, le=25.68)
    lng: float = Field(ge=85.03, le=85.25)
    accuracyM: float = Field(ge=0)
    source: str = Field(pattern=r"^(map_pin|browser)$")


class Report(Body):
    location: Pin
    clientRequestId: str = Field(min_length=1, max_length=300)
    text: str = Field(default="", max_length=4000)
    audioKey: str = Field(default="", pattern=r"^media/web/[0-9a-f]{32}\.(webm|ogg|mp3|m4a|wav)$")
    imageKey: str = Field(default="", pattern=r"^web/[0-9a-f]{32}\.(jpg|png|webp)$")
    phone: str = Field(default="", pattern=r"^\+?[0-9]{10,15}$")
    language: str = Field(default="", max_length=32)


class Answer(Body):
    question: str = Field(min_length=1, max_length=300)
    answer: str = Field(min_length=1, max_length=4000)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class ReportApi:
    def __init__(self, table: Any, repo: CaseRepository, s3: BaseClient, pepper: bytes) -> None:
        self.table, self.repo, self.s3, self.pepper = table, repo, s3, pepper

    def mac(self, value: str) -> str:
        return hmac.digest(self.pepper, value.encode(), "sha256").hex()

    def read(self, pk: str) -> dict:
        return self.table.get_item(Key={"PK": pk, "SK": "META"}, ConsistentRead=True).get(
            "Item", {}
        )

    def allow(self, ip: str) -> bool:
        bucket = int(self.repo.clock.now().timestamp()) // 60
        try:
            self.table.update_item(
                Key={"PK": f"WEBRATE#{bucket}#{self.mac('ip:' + ip)}", "SK": "META"},
                UpdateExpression="SET #ttl = :expiry ADD hits :one",
                ConditionExpression="attribute_not_exists(hits) OR hits < :limit",
                ExpressionAttributeNames={"#ttl": "ttl"},
                ExpressionAttributeValues={
                    ":expiry": (bucket + 2) * 60,
                    ":one": 1,
                    ":limit": LIMIT,
                },
            )
        except ClientError as error:
            if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise
            return False
        return True

    def upload(self, body: Upload) -> dict:
        extension = TYPES.get(body.kind, {}).get(body.contentType)
        if not extension:
            raise ValueError("Unsupported media")
        audio = body.kind == "audio"
        key = f"{'media/' if audio else ''}web/{secrets.token_hex(16)}.{extension}"
        bucket = os.environ["AUDIO_BUCKET" if audio else "QUARANTINE_BUCKET"]
        post = self.s3.generate_presigned_post(
            Bucket=bucket,
            Key=key,
            ExpiresIn=300,
            Fields={"Content-Type": body.contentType},
            Conditions=[
                {"Content-Type": body.contentType},
                ["content-length-range", 1, body.sizeBytes],
            ],
        )
        return dict(post, key=key)

    def create(self, body: Report) -> tuple[int, dict]:
        request = "web:" + self.mac("request:" + body.clientRequestId)
        report_key = "REPORT#" + digest(request)
        fingerprint = self.mac("body:" + body.model_dump_json())
        row = self.read(report_key)
        if not row:
            now = self.repo.clock.now()
            nonce = secrets.token_hex(16)
            lang = (
                body.language
                if body.language in ("en", "hi-Latn", "hi-Deva")
                else (
                    "hi-Deva"
                    if body.language.startswith("hi")
                    else parties.language(body.text, "en")
                )
            )
            party = PartyRef(request[4:], "reporter", "web", lang, now)
            phone = body.phone.removeprefix("+")
            if len(phone) == 10 and not body.phone.startswith("+"):
                phone = "91" + phone
            phone_hash = self.mac("+" + phone) if phone else None
            media_key = body.audioKey or body.imageKey
            kind = (
                "audio"
                if body.audioKey
                else "image"
                if body.imageKey
                else "text"
                if body.text
                else "location"
            )
            pin = body.location
            message = InboundMessage.model_validate(
                {
                    "channel": "web",
                    "channel_message_id": request,
                    "received_at": now,
                    "sender": {"phone_hash": phone_hash},
                    "kind": kind,
                    "text": body.text or None,
                    "location": {
                        "lat": pin.lat,
                        "lng": pin.lng,
                        "accuracy_m": pin.accuracyM,
                        "source": pin.source,
                    },
                    "media": {
                        "channel_media_id": media_key,
                        "s3_key": media_key,
                        "mime_type": next(
                            mime
                            for mime, ext in TYPES[kind].items()
                            if media_key.endswith("." + ext)
                        ),
                    }
                    if media_key
                    else None,
                }
            )
            party_write = self.repo.put(
                "PARTY#" + party.id,
                channel="web",
                role="reporter",
                language=lang,
                **({"phoneHash": phone_hash} if phone_hash else {}),
            )

            def status_index(event: EventEnvelope) -> tuple[dict, ...]:
                return (
                    self.repo.put(
                        "WEBSTATUS#" + digest(self.token(nonce)),
                        caseId=event.payload["case_id"],
                        partyId=party.id,
                        language=lang,
                        ttl=int(now.timestamp()) + 30 * 86400,
                    ),
                )

            intake.record(
                message,
                party,
                party_write,
                self.table,
                self.repo,
                intake.DEFAULT_GEOCODER,
                related=status_index,
                report_fields={
                    "nonce": nonce,
                    "fingerprint": fingerprint,
                    **{
                        k: v
                        for k, v in {"audioKey": body.audioKey, "imageKey": body.imageKey}.items()
                        if v
                    },
                },
            )
            row = self.read(report_key)
        if row["fingerprint"] != fingerprint:
            return 409, {"message": "clientRequestId already used"}
        event = EventEnvelope.model_validate(row["event"])
        intake.publish(self.table, event)
        token = self.token(row["nonce"])
        ref = self.repo.get(row["caseId"]).short_ref
        text = quote(f"{ref} {token}")
        return 201, {
            "caseRef": ref,
            "statusToken": token,
            "whatsappLink": f"https://wa.me/{os.environ['REPORT_WHATSAPP_NUMBER']}?text={text}",
        }

    def token(self, nonce: str) -> str:
        # A random nonce and a domain-separated PRF let retries recover the same
        # 128-bit bearer token. Only its digest is stored for lookup.
        return self.mac("report-status:" + nonce)[:32]

    def change(self, link: dict, answer: Answer | None) -> int:
        cid = link["caseId"]
        marker = "WEBANSWER#" + self.mac(answer.model_dump_json()) if answer else "WEBCANCEL"
        for _ in range(5):
            case = self.repo.get(cid)
            if saved := self.repo.read(cid, marker):
                if answer:
                    intake.publish(self.table, EventEnvelope.model_validate(saved["event"]))
                return 204
            now = self.repo.clock.now()
            if answer:
                if case.state not in OPEN:
                    return 409
            elif now - case.created_at >= intake.WINDOW or not can_transition(
                case.state, "CANCELLED", "reporter"
            ):
                return 409
            eid = str(ULID())
            event = EventEnvelope(
                spec_version="1.0",
                event_id=eid,
                type="case.content_added" if answer else "case.cancelled",
                occurred_at=now,
                source="channel.web",
                mode=case.mode,
                city_id=case.city_id,
                actor={"type": "reporter", "ref": link["partyId"]},
                idempotency_key=f"web:{eid}",
                correlation={"case_id": cid},
                payload={"case_id": cid, **({"report_id": eid} if answer else {})},
            )
            pk = f"CASE#{cid}"
            writes = [self.repo.put(pk, marker, event=event.model_dump(mode="json"))]
            if answer:
                writes.extend(
                    [
                        self.repo.put(
                            f"REPORT#{eid}",
                            caseId=cid,
                            reportId=eid,
                            channel="web",
                            receivedAt=stamp(now),
                            kind="text",
                            text=intake.PHONE.sub("[phone]", answer.answer),
                            question=intake.PHONE.sub("[phone]", answer.question),
                            ttl=int(now.timestamp()) + 30 * 86400,
                        ),
                        self.repo.put(pk, f"REPORT#{stamp(now)}#{eid}", reportId=eid),
                    ]
                )
            try:
                CaseService(self.repo).transition(
                    case,
                    event,
                    None if answer else "CANCELLED",
                    related=tuple(writes),
                )
            except ConditionFailed:
                continue
            if answer:
                intake.publish(self.table, event)
            return 204
        return 409


# English, Hindi in Latin script, and Hindi in Devanagari.
LABELS = {
    "NEW": ("Report received", "Report mil gayi", "रिपोर्ट मिल गई"),
    "NEEDS_INFO": ("More information needed", "Aur jaankari chahiye", "और जानकारी चाहिए"),
    "DISPATCHING": ("Looking for a volunteer", "Volunteer dhoondh rahe hain", "स्वयंसेवक खोज रहे हैं"),
    "ESCALATED": (
        "Coordinator looking for help",
        "Coordinator madad dhoondh rahe hain",
        "समन्वयक मदद खोज रहे हैं",
    ),
    "ASSIGNED": ("Volunteer on the way", "Volunteer raaste mein hain", "स्वयंसेवक रास्ते में हैं"),
    "ON_SITE": ("Volunteer arrived", "Volunteer pahunch gaye", "स्वयंसेवक पहुँच गए"),
    "RESOLVED": ("Help provided", "Madad mil gayi", "मदद मिल गई"),
    "MERGED": (
        "Combined with another report",
        "Doosri report se jod diya",
        "दूसरी रिपोर्ट से जोड़ दिया",
    ),
    "CANCELLED": ("Report cancelled", "Report radd ho gayi", "रिपोर्ट रद्द हो गई"),
}


def status(api: ReportApi, link: dict) -> dict:
    meta = api.repo.read(link["caseId"])
    case = Case.model_validate(meta)
    lang = link["language"]
    label = LABELS[case.state][("en", "hi-Latn", "hi-Deva").index(lang)]
    result = {"caseRef": case.short_ref, "stateLabel": label}
    if case.state == "NEEDS_INFO" and (version := meta.get("triageVersion")):
        record = api.repo.read(case.case_id, f"TRIAGE#{version}")
        question = record.get("record", {}).get("output", {}).get("follow_up_question")
        entry = CATALOGUE.get(f"reporter.followup.{question}")
        if entry:
            prompt, mark, _ = entry[lang].partition("?")
            result["question"] = prompt + mark
    return result


@cache
def resources() -> ReportApi:
    if os.environ["REPORT_WHATSAPP_NUMBER"] == "910000000000":
        logging.getLogger(__name__).info("Simulated phone")
    table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
    repo = CaseRepository(boto3.client("dynamodb"), table.name, SystemClock())
    secret = boto3.client("secretsmanager").get_secret_value(SecretId=os.environ["PEPPER_ARN"])
    s3 = boto3.client(
        "s3", config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"})
    )
    return ReportApi(table, repo, s3, secret["SecretString"].encode())


ROUTES = {
    ("POST", "/v1/uploads"): Upload,
    ("POST", "/v1/reports"): Report,
    ("GET", "/v1/reports/{statusToken}"): None,
    ("POST", "/v1/reports/{statusToken}/answers"): Answer,
    ("POST", "/v1/reports/{statusToken}/cancel"): None,
}


def dispatch(event: dict, headers: dict, api: ReportApi) -> tuple[int, dict | None]:
    route = (event["httpMethod"], event["resource"])
    if route not in ROUTES:
        return 404, {"message": "not found"}
    if not api.allow(event["requestContext"]["identity"]["sourceIp"]):
        return 429, {"message": "rate limit exceeded"}
    model = ROUTES[route]
    raw = event.get("body")
    if model:
        if headers.get("content-type", "").split(";")[
            0
        ].strip().lower() != "application/json" or event.get("isBase64Encoded"):
            raise ValueError("Expected JSON")
        body = model.model_validate_json(raw or "")
        if isinstance(body, Upload):
            return 200, api.upload(body)
        if isinstance(body, Report):
            return api.create(body)
    elif raw:
        raise ValueError("Unexpected body")
    token = (event.get("pathParameters") or {}).get("statusToken", "")
    if not re.fullmatch("[0-9a-f]{32}", token):
        return 404, {"message": "not found"}
    link = api.read("WEBSTATUS#" + digest(token))
    if not link or link["ttl"] <= int(api.repo.clock.now().timestamp()):
        return 404, {"message": "not found"}
    if route[0] == "GET":
        return 200, status(api, link)
    return api.change(link, body if model else None), None


def handler(event: dict, context: object) -> dict:
    incoming = {name.lower(): value for name, value in (event.get("headers") or {}).items()}
    origin = incoming.get("origin")
    headers = {"Vary": "Origin", "Cache-Control": "no-store"}
    if origin and origin in os.environ["REPORT_ORIGINS"].split(","):
        headers["Access-Control-Allow-Origin"] = origin
    if event["httpMethod"] == "OPTIONS":
        allowed = (incoming.get("access-control-request-method"), event["resource"]) in ROUTES
        code, result = 403, None
        if allowed and "Access-Control-Allow-Origin" in headers:
            headers.update(
                {
                    "Access-Control-Allow-Methods": incoming["access-control-request-method"],
                    "Access-Control-Allow-Headers": "Content-Type",
                    "Vary": "Origin, Access-Control-Request-Method",
                }
            )
            code = 204
    else:
        try:
            code, result = dispatch(event, incoming, resources())
        except (ValidationError, ValueError):
            code, result = 400, {"message": "invalid request"}
        except (ClientError, RuntimeError):
            code, result = 503, {"message": "try again"}
    if result is not None:
        headers["Content-Type"] = "application/json"
    return {
        "statusCode": code,
        "headers": headers,
        "body": json.dumps(result) if result is not None else "",
    }
