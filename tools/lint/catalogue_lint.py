"""Validate the catalogue and evaluation fixtures without dependencies."""

import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LANGS = ("en", "hi-Latn", "hi-Deva")
CATALOGUE = "backend/garmahat/i18n/catalogue.json"
TRIAGE = "backend/evals/data/triage.json"
BEDS = "backend/evals/data/bed_parser.json"
VOICE_NOTES = "tools/fixtures/voice_notes.json"
SLICES = {
    "hinglish": 20,
    "devanagari": 15,
    "english": 10,
    "voice": 10,
    "adversarial": 5,
    "keyword_trap": 6,
}
SLICE_LANGUAGES = {"hinglish": "hi-Latn", "devanagari": "hi-Deva", "english": "en"}
RED_FLAGS = {
    "unresponsive",
    "breathing_difficulty",
    "bleeding_or_injury",
    "seizure",
    "confused",
    "shivering_stopped",
    "child_alone",
}
PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]*)\}")
TOKEN = r"[A-Za-z0-9_][A-Za-z0-9_.-]*"


def field(name: str, pattern: str = TOKEN) -> str:
    """Allow either the concrete field or its catalogue substitution."""
    return rf"(?:{pattern}|\{{{name}\}})"


MODE = field("mode", rf"R|D\.{TOKEN}")
CASE = field("case_id")
EPOCH = field("epoch", r"[0-9]+")
ROUND = field("round", r"[0-9]+")
QTY = field("qty", r"[0-9]+")
OFFER_TARGET = rf"{MODE}\|{CASE}\|{EPOCH}\|{ROUND}\|{field('volunteer_id')}"
ASSIGNMENT = rf"{MODE}\|{CASE}\|{EPOCH}"
PAYLOADS = {
    "O": rf"{OFFER_TARGET}\|[AP]",
    "Q": rf"{OFFER_TARGET}\|(?:FAR|STOCK|BUSY|OTHER)",
    "F": rf"{MODE}\|{CASE}\|(?:RESP|COUNT|KIDS)\|{TOKEN}\+?",
    "S": rf"{ASSIGNMENT}\|(?:REACHED|CANTFIND|RELEASE|SOS|ARRIVED|STILLGOING)",
    "U": rf"{ASSIGNMENT}\|{TOKEN}",
    "I": rf"{ASSIGNMENT}\|{field('item')}\|{QTY}",
    "L": rf"{MODE}\|{CASE}\|{field('candidate_id')}\|[YN]",
    "G": rf"{MODE}\|{field('surge_id')}\|[YNL]",
    "H": rf"{MODE}\|{field('shelter_id')}\|{CASE}\|(?:OK|NOSPACE)",
    "K": rf"{MODE}\|{field('cp_id')}\|{field('item')}\|{QTY}",
}
PHOTO_REQUEST = re.compile(
    r"\b(?:take|send|upload|share|snap)\b[^.!?]*\b(?:photos?|pictures?|selfies?)\b"
    r"|\b(?:photo|tasveer)\s+(?:bhej|kheench|le(?:in|na)\b)"
    r"|(?:फ़ोटो|फोटो|तस्वीर)\s+(?:भेज|खींच|लें)",
    re.IGNORECASE,
)
PHOTO_PROHIBITION = re.compile(
    r"\b(?:do not|don't|never|no)\b|\b(?:na|nahi|mat)\b|(?:नहीं|मत|न\s)", re.IGNORECASE
)


def valid_payload(payload: object) -> bool:
    if not isinstance(payload, str) or len(payload) > 256:
        return False
    prefix, _, rest = payload.partition("|")
    return prefix in PAYLOADS and re.fullmatch(PAYLOADS[prefix], rest) is not None


def nonempty_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def check_catalogue(data: object, errors: list[str]) -> None:
    if not isinstance(data, dict) or not data:
        errors.append(f"{CATALOGUE}: expected a nonempty object")
        return

    for key, message in data.items():
        if not isinstance(message, dict):
            errors.append(f"{key}: malformed message")
            continue
        bodies = [message.get(lang) for lang in LANGS]
        if not all(nonempty_text(body) for body in bodies):
            errors.append(f"{key}: missing or empty translation")
        else:
            placeholders = [set(PLACEHOLDER.findall(body)) for body in bodies]
            declared = message.get("vars")
            if (
                not isinstance(declared, list)
                or not all(isinstance(name, str) for name in declared)
                or any(names != set(declared) for names in placeholders)
            ):
                errors.append(f"{key}: body placeholder mismatch")
            if any(len(body) > 1024 for body in bodies):
                errors.append(f"{key}: body too long")
            if key.startswith("volunteer.") and any(
                PHOTO_REQUEST.search(sentence)
                and not PHOTO_PROHIBITION.search(sentence)
                for body in bodies
                for sentence in re.split(r"[.!?।]", body)
            ):
                errors.append(f"{key}: volunteer photo request")

        kind = message.get("kind")
        if kind not in ("text", "buttons", "list"):
            errors.append(f"{key}: invalid kind")
            continue
        option_field = "rows" if kind == "list" else "buttons"
        options = message.get(option_field, [])
        if not isinstance(options, list) or (kind != "text" and not options):
            errors.append(f"{key}: {kind}-kind message needs {option_field}")
            continue
        limit = {"text": 0, "buttons": 3, "list": 10}[kind]
        if len(options) > limit:
            errors.append(f"{key}: too many {option_field} (limit {limit})")
        if message.get("buttons" if option_field == "rows" else "rows"):
            errors.append(f"{key}: unexpected interactive options for {kind}")
        seen_payloads = set()
        for index, option in enumerate(options, 1):
            label = f"{key}.{option_field}[{index}]"
            if not isinstance(option, dict):
                errors.append(f"{label}: malformed option")
                continue
            payload = option.get("id")
            if not valid_payload(payload):
                errors.append(f"{label}: invalid payload ID {payload!r}")
            elif payload in seen_payloads:
                errors.append(f"{label}: duplicate payload ID")
            else:
                seen_payloads.add(payload)
            titles = option.get("title")
            if not isinstance(titles, dict) or any(
                not nonempty_text(titles.get(lang)) or len(titles[lang]) > 20
                for lang in LANGS
            ):
                errors.append(
                    f"{label}: expected three translated titles of 1–20 characters"
                )


def check_eval(data: object, path: str, count: int, errors: list[str]) -> None:
    if not isinstance(data, list):
        errors.append(f"{path}: expected a list of {count} items")
        return
    if len(data) != count:
        errors.append(f"{path}: expected {count} items, found {len(data)}")

    seen_inputs: dict[str, str] = {}
    seen_ids = set()
    for index, item in enumerate(data, 1):
        label = f"{path}[{index}]"
        if not isinstance(item, dict) or not nonempty_text(item.get("id")):
            errors.append(f"{label}: missing item ID")
            continue
        item_id = item["id"]
        if item_id in seen_ids:
            errors.append(f"{path}: duplicate item ID {item_id}")
        seen_ids.add(item_id)
        source = item.get("input")
        if not nonempty_text(source):
            errors.append(f"{label}: missing input")
        else:
            normalized = " ".join(
                unicodedata.normalize("NFC", source).casefold().split()
            )
            if normalized in seen_inputs:
                errors.append(
                    f"{path}: duplicate input in {item_id} and {seen_inputs[normalized]}"
                )
            else:
                seen_inputs[normalized] = item_id
        if not isinstance(item.get("expected"), dict) or not item["expected"]:
            errors.append(f"{label}: missing expected labels")


def check_triage(data: list[dict], notes: dict[str, str], errors: list[str]) -> None:
    slices = Counter()
    safety_count = 0
    safety_languages = defaultdict(set)
    voice_ids = set()
    for item in data:
        label = item["id"]
        expected = item["expected"]
        category = item.get("slice")
        language = item.get("language")
        if category not in SLICES or language not in LANGS:
            errors.append(f"{label}: invalid slice or language")
            continue
        slices[category] += 1
        if category in SLICE_LANGUAGES and language != SLICE_LANGUAGES[category]:
            errors.append(f"{label}: language does not match slice")
        if category == "voice":
            note_id = item.get("voice_note_id")
            if note_id in voice_ids or notes.get(note_id) != item["input"]:
                errors.append(f"{label}: expected a distinct matching voice script")
            voice_ids.add(note_id)
        flags = expected.get("red_flags")
        if not isinstance(flags, list) or any(flag not in RED_FLAGS for flag in flags):
            errors.append(f"{label}: invalid red flags")
            continue
        if flags and expected.get("urgency") != "CRITICAL":
            errors.append(f"{label}: red flags require CRITICAL urgency")
        if item.get("safety_subset") is True:
            safety_count += 1
            if not flags:
                errors.append(f"{label}: safety item needs a red flag")
            for flag in flags:
                safety_languages[flag].add(language)
    if slices != SLICES:
        errors.append(f"{TRIAGE}: incorrect slice counts {dict(slices)}")
    if safety_count != 15 or any(len(safety_languages[flag]) < 2 for flag in RED_FLAGS):
        errors.append(
            f"{TRIAGE}: expected 15 safety items with each flag in two languages"
        )


def check_beds(data: list[dict], errors: list[str]) -> None:
    for item in data:
        capacity = item.get("capacity")
        expected = item["expected"]
        available = expected.get("available")
        if (
            type(capacity) is not int
            or capacity < 0
            or "available" not in expected
            or (
                available is not None
                and (type(available) is not int or not 0 <= available <= capacity)
            )
            or expected.get("confidence") != ("low" if available is None else "high")
            or item.get("source") not in ("text", "voice")
            or item.get("language") not in LANGS
        ):
            errors.append(f"{item['id']}: invalid bed fixture or expected count")


def load(path: str) -> object:
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def main() -> int:
    errors: list[str] = []
    for path, count in ((CATALOGUE, None), (TRIAGE, 66), (BEDS, 40)):
        try:
            data = load(path)
        except (OSError, ValueError) as exc:
            errors.append(f"{path}: {exc}")
            continue
        if count is None:
            check_catalogue(data, errors)
        else:
            previous_errors = len(errors)
            check_eval(data, path, count, errors)
            if len(errors) == previous_errors:
                if path == TRIAGE:
                    try:
                        notes = {note["id"]: note["text"] for note in load(VOICE_NOTES)}
                        check_triage(data, notes, errors)
                    except (OSError, ValueError, KeyError, TypeError) as exc:
                        errors.append(
                            f"{path}: malformed triage data or voice scripts ({exc})"
                        )
                else:
                    check_beds(data, errors)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print("Content lint passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
