from unittest.mock import Mock

import pytest

from evals.beds import evaluate
from garmahat.domain.bed_parser import Count, Estimate, parse_beds, parse_rules
from garmahat.llm import StubLlmClient


@pytest.mark.parametrize(
    ("text", "n"),
    [
        ("३२", 32),
        ("आज 7 बेड खाली हैं ।", 7),  # Transcribe hi-IN output for VN-21 on the stage
        ("अभी तीन बिस्तर खाली हैं।", 3),
        ("abhi 4 bed khaali hain", 4),
        ("चौंतीस बिस्तर खाली हैं।", 34),
        ("अड़तालीस", 48),
        ("pachaas", 50),
        ("सात और आ सकते हैं", 7),
        ("do aur aa sakte hain", 2),
        ("ten more can come", 10),
        ("Forty-two free", 42),
        ("0", 0),
        ("bhar gaya", 0),
        ("कहीं नहीं", None),
        ("do din se", None),
        ("दो दिन से खाली", None),
        ("not full", None),
        ("3 or 4 free", None),
        ("full 2 free", None),
        ("-2 free", None),
        ("2.5", None),
        ("५१", None),
        ("5 free out of 6", None),
    ],
)
def test_rules(text: str, n: int | None) -> None:
    assert parse_rules(text, 50) == (Count(n, 1.0, "rules") if n is not None else None)


@pytest.mark.parametrize(
    ("n", "confidence", "accepted"),
    [(5, 0.7, True), (0, 1, True), (2, 0.69, False), (-1, 1, False), (6, 1, False)],
)
def test_agent(n: int, confidence: float, accepted: bool) -> None:
    client = Mock()
    assert parse_beds("full", 5, 1, client) == Count(0, 1, "rules")
    client.extract.assert_not_called()
    client.extract.return_value.output = Estimate(
        free_beds=n, confidence=confidence, interpretation="test"
    )
    result = parse_beds("unclear", 5, 1, client)
    assert result == (Count(n, confidence, "agent") if accepted else None)
    task, _, content, *_ = client.extract.call_args.args
    assert task == "bed_parser" and content == {"text": "unclear", "capacity": 5, "last_count": 1}
    client.extract.side_effect = TimeoutError
    assert parse_beds("unclear", 5, 1, client) is None


@pytest.mark.parametrize(
    ("text", "n"),
    [
        # Transcribe hi-IN output for a team-recorded caretaker note with an intro (19 Dec stage).
        ("हांजी दानापुर शेल्टर से बोल रहा हूँ आज 7 बिट काली है ।", 7),
        ("Haan ji, aaj saat bed khaali hain bhaiya", 7),
        ("", None),
        ("aaj 7 nahi 5", None),
        ("2 ghante mein 4", None),
        ("दो दिन से खाली", None),
        ("3 ya 4", None),
        ("7.5", None),
        ("कल 6 थे", None),
    ],
)
def test_stub_one_number(text: str, n: int | None) -> None:
    out = StubLlmClient().extract("bed_parser", "", {"text": text}, Estimate, 1).output
    assert out.free_beds == n and out.confidence == (0 if n is None else 0.75)


def test_stub_and_offline_gate() -> None:
    assert StubLlmClient().extract("bed_parser", "", {}, Estimate, 1).output.free_beds is None
    assert evaluate()
