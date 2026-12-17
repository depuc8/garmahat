from pathlib import Path

import pytest
from tools.lint.no_photo_lint import asks_for_photo, check_strings, check_web


@pytest.mark.parametrize(
    "copy",
    (
        "Please photograph the person.",
        "No time to waste, send a picture of them.",
        "Record the location, but take a selfie with them.",
        "Unki photo bhejo.",
        "कृपया उनकी फ़ोटो भेजें।",
    ),
)
def test_photo_requests_in_nested_catalogue_fields(copy: str) -> None:
    errors: list[str] = []
    check_strings({"reporter.help": {"buttons": [{"title": {"lang": copy}}]}}, "fixture", errors)
    assert errors == ["fixture.reporter.help.buttons[0].title.lang: photo request"]


@pytest.mark.parametrize(
    "copy",
    (
        "Do not take or send photos of the person.",
        "Images you send are discarded on arrival.",
        "Photo na lein.",
        "फोटो न लें।",
    ),
)
def test_photo_prohibitions_and_discard_notices_pass(copy: str) -> None:
    assert not asks_for_photo(copy)


def test_web_lint_rejects_planted_jsx_and_template_strings(tmp_path: Path) -> None:
    fixture = tmp_path / "bad.tsx"
    fixture.write_text(
        """
// Send a photo in this comment.
const notice = "Images are discarded on arrival.";
const prompt = `Send a picture of ${person}.`;
const form = <button aria-label="Unki photo bhejo">Take a selfie with them</button>;
""",
        encoding="utf-8",
    )
    errors: list[str] = []
    check_web(tmp_path, errors)
    assert errors == [f"{fixture}:{line}: photo request" for line in (4, 5, 5)]
