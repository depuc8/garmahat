"""Presign simulator media uploads."""

import os
import re
from secrets import randbits
from time import time_ns
from typing import Any

import boto3
from botocore.config import Config

MAX_BYTES = 5 * 1024 * 1024
ULID_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def handler(event: dict[str, Any], _context: object) -> dict[str, str]:
    """Return the AWSJSON representation of a signed S3 PUT."""
    args = event["arguments"]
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
