"""Remove sensitive values from structured and plain-text logs."""

import json
import logging
import re
import unicodedata
from typing import Any

MASK = "[redacted]"
SENSITIVE_KEYS = frozenset(
    [
        "phone",
        "phoneenc",
        "phone_enc",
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
        "address",
    ]
)
EMAIL = re.compile(r"[\w.+%'-]+@[\w-]+(?:\.[\w-]+)+")
PHONE = re.compile(
    r"(?<![\w+])(?:\+\d(?:[ \-]?\d){6,14}|"
    r"[9९][1१][ \-]?\d{5}[ \-]?\d{5}|\d{5}[ \-]\d{5}|\d{3}[ \-]\d{3}[ \-]\d{4}|\d{8,})(?!\w)"
)
RECORD_FIELDS = frozenset(logging.makeLogRecord({}).__dict__) | {"message", "asctime"}


def _mask_phone(match: re.Match[str]) -> str:
    number = match[0]
    digits = "".join(str(unicodedata.decimal(digit)) for digit in number if digit.isdecimal())
    if len(digits) == 12 and digits.startswith("91"):
        return "+91" + "•" * 9 + digits[-2:]
    return ("+" if number.startswith("+") else "") + "•" * (len(digits) - 2) + digits[-2:]


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: MASK if isinstance(key, str) and key.casefold() in SENSITIVE_KEYS else redact(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact(item) for item in value)
    if isinstance(value, str):
        # Webhook envelopes and structured extras can contain nested JSON strings.
        if value.lstrip().startswith(("{", "[")):
            try:
                decoded = json.loads(value)
            except ValueError:
                pass
            else:
                cleaned = redact(decoded)
                return json.dumps(cleaned, ensure_ascii=False) if cleaned != decoded else value
        return PHONE.sub(_mask_phone, EMAIL.sub(MASK, value))
    return value


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.msg)
        record.args = redact(record.args)
        if record.args:
            # Also catch values split across placeholders or rendered from numbers.
            try:
                rendered = record.getMessage()
            except (ValueError, TypeError, KeyError):
                record.msg, record.args = MASK, ()
            else:
                cleaned = redact(rendered)
                if cleaned != rendered:
                    record.msg, record.args = cleaned, ()
        for key in record.__dict__.keys() - RECORD_FIELDS:
            record.__dict__[key] = redact({key: record.__dict__[key]})[key]
        return True


_FILTER = RedactingFilter()


def install() -> None:
    root = logging.getLogger()
    root.addFilter(_FILTER)
    # Logger filters are bypassed when named loggers propagate to root handlers.
    for handler in root.handlers:
        handler.addFilter(_FILTER)
