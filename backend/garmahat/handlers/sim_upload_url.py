"""Presign simulator media uploads and playback."""

import json
import os
import re
from datetime import UTC, datetime, timedelta
from secrets import randbits
from time import time_ns
from typing import Any

import boto3
from botocore.config import Config

from garmahat.services.workflow import repository

MAX_BYTES = 5 * 1024 * 1024
ULID_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def media_url(phone_id: str, key: str) -> dict[str, str] | None:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", phone_id):
        return None
    if re.fullmatch(rf"sim-media/{re.escape(phone_id)}/[{ULID_ALPHABET}]{{26}}", key):
        bucket = os.environ["SIM_MEDIA_BUCKET"]
    elif re.fullmatch(r"out/[A-Za-z0-9_-]{1,128}/[A-Z_+]+/(hi|en)-IN\.ogg", key):
        # Audio-out objects can be shared across channels and phones. Authorize the
        # exact key against the outbound audio bubble in this phone's thread.
        if not any(
            row.get("kind") == "audio"
            and row.get("direction") == "out"
            and json.loads(row["payload"]).get("mediaKey") == key
            for row in repository().query(f"SIMPHONE#{phone_id}", "MSG#")
        ):
            return None
        bucket = os.environ["AUDIO_OUT_BUCKET"]
    else:
        return None
    s3 = boto3.client("s3", config=Config(signature_version="s3v4"))
    expires_at = datetime.now(UTC) + timedelta(minutes=5)
    url = s3.generate_presigned_url(
        "get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=300
    )
    return {"url": url, "expiresAt": expires_at.isoformat()}


def handler(event: dict[str, Any], _context: object) -> dict[str, str] | None:
    """Return the AWSJSON object for the selected signed S3 operation."""
    args = event["arguments"]
    if event.get("operation") == "read":
        return media_url(args["phoneId"], args["mediaKey"])
    phone_id = args["phoneId"]
    content_type = args["contentType"]
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", phone_id):
        raise ValueError("Invalid simulator phone ID")
    media_type = content_type.split(";", 1)[0].lower()
    is_audio = re.fullmatch(r"audio/[a-z0-9!#$&^_.+-]+", media_type)
    if not content_type.isprintable() or (
        media_type not in {"image/jpeg", "image/png"} and not is_audio
    ):
        raise ValueError("Unsupported simulator media content type")
    # GraphQL has no size argument. Bind the PUT to the file length supplied
    # in the GraphQL HTTP request; S3 verifies the signed Content-Length.
    length = event.get("request", {}).get("headers", {}).get("x-sim-content-length", "")
    if (
        not isinstance(length, str)
        or not re.fullmatch(r"[0-9]{1,7}", length)
        or not 1 <= int(length) <= MAX_BYTES
    ):
        raise ValueError("Invalid simulator media length")
    value = ((time_ns() // 1_000_000) << 80) | randbits(80)
    ulid = "".join(ULID_ALPHABET[(value >> shift) & 31] for shift in range(125, -1, -5))
    key = f"sim-media/{phone_id}/{ulid}"
    s3 = boto3.client("s3", config=Config(signature_version="s3v4"))
    url = s3.generate_presigned_url(
        "put_object",
        Params={
            "Bucket": os.environ["SIM_MEDIA_BUCKET"],
            "Key": key,
            "ContentType": content_type,
            "ContentLength": int(length),
        },
        ExpiresIn=300,
    )
    # AWSJSON from a Lambda resolver: return the object; a pre-encoded string arrives double-encoded.
    return {"url": url, "key": key}
