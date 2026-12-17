"""Flag photo requests in messaging catalogue and web copy."""

import html
import json
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CATALOGUE = "backend/garmahat/i18n/catalogue.json"

PHOTO_NOUN = r"(?:photos?|photographs?|pictures?|pics?|selfies?|images?)"
PHOTO_REQUEST = re.compile(
    rf"\b(?:take|send|upload|share|snap|capture|attach|submit|provide|add|post|click)\b.*?\b{PHOTO_NOUN}\b"
    rf"|\b{PHOTO_NOUN}\b.*?\b(?:bhej\w*|khee?nch\w*|le(?:in|na|lo)|kh[ií]cho)\b"
    r"|\b(?:tasvee?r|tasvi?r|foto)\b.*?\b(?:bhej\w*|khee?nch\w*|le(?:in|na|lo))\b"
    r"|(?:फ़ोटो|फोटो|फ़ोटोग्राफ़|तस्वीर|सेल्फी|चित्र).*?(?:भेज|खींच|खीच|लें|लेना|लीजिए|अपलोड|साझा|चाहिए)"
    r"|\b(?:photograph|picture)\s+(?:the|a|this|that|them\b|him\b|her\b)"
    rf"|\b{PHOTO_NOUN},?\s+please\b"
    rf"|\b{PHOTO_NOUN}\s+(?:of|with)\s+(?:the\s+(?:person|reporter|patient|beneficiary)|them|him|her)\b",
    re.IGNORECASE,
)
PHOTO_PROHIBITION = re.compile(
    r"\b(?:do not|don['’]t|never|cannot|can['’]t)\b|\b(?:na|nahi|nahin|mat)\b|(?:नहीं|मत|न\s)",
    re.IGNORECASE,
)
CLAUSE = re.compile(r"[.!?।;:]|\b(?:but|however|lekin|magar)\b|लेकिन|मगर", re.IGNORECASE)


def asks_for_photo(value: str) -> bool:
    value = " ".join(unicodedata.normalize("NFKC", html.unescape(value)).split())
    for clause in CLAUSE.split(value):
        request = PHOTO_REQUEST.search(clause)
        if request and not PHOTO_PROHIBITION.search(clause):
            return True
    return False


def check_strings(value: object, label: str, errors: list[str]) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            check_strings(child, f"{label}.{key}", errors)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            check_strings(child, f"{label}[{index}]", errors)
    elif isinstance(value, str) and asks_for_photo(value):
        errors.append(f"{label}: photo request")


def check_web(web: Path, errors: list[str]) -> None:
    extensions = {".ts", ".tsx", ".js", ".jsx", ".mts", ".cts", ".mjs", ".cjs"}
    sources = []
    for folder, dirs, files in web.walk():
        dirs[:] = [
            name
            for name in dirs
            if name not in {"node_modules", "dist", "coverage", "e2e"} and not name.startswith(".")
        ]
        for name in files:
            path = folder / name
            if path.suffix == ".html":
                check_strings(path.read_text(encoding="utf-8"), str(path), errors)
            if (
                path.suffix in extensions
                and not re.search(r"\.(?:test|spec|d)\.", name)
                and name != "mockServiceWorker.js"
            ):
                sources.append(path)
    if not sources:
        return
    output = subprocess.run(
        ["node", str(ROOT / "tools/lint/web_strings.cjs"), *sorted(sources)],
        check=True,
        capture_output=True,
        text=True,
    )
    for path, line, value in json.loads(output.stdout):
        # The dashboard simulator attaches a fixture image for the discard path.
        if (
            value == "Upload photo"
            and Path(path) == web / "packages/shared/src/components/Composer.tsx"
        ):
            continue
        check_strings(value, f"{path}:{line}", errors)


def main() -> int:
    errors: list[str] = []
    check_strings(json.loads((ROOT / CATALOGUE).read_text(encoding="utf-8")), CATALOGUE, errors)
    check_web(ROOT / "web", errors)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print("No-photo lint passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
