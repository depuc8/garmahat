"""The keyword path needs no model, no network and no table."""

import json
from pathlib import Path

import pytest

from garmahat.services.medical import answer, cues

EVALS = json.loads((Path(__file__).parents[2] / "evals/data/triage.json").read_text())
ASKED = "2026-12-17T10:00:00.000000Z"


def row(text: str = "", **extra: str) -> dict:
    return {"text": text, "receivedAt": "2026-12-17T10:00:01.000000Z", **extra}


@pytest.mark.parametrize(
    "text,flags",
    [
        ("woh hil nahi rahe, saans dheemi hai", ["breathing_difficulty", "unresponsive"]),
        ("वो बेहोश हैं", ["unresponsive"]),
        ("not breathing, please come", ["breathing_difficulty"]),
        ("ek bachcha akela hai footpath par", ["child_alone"]),
    ],
)
def test_strong_cue_flags_without_a_model(text: str, flags: list[str]) -> None:
    found = cues([row(text)])
    assert sorted(found.red) == flags
    assert not found.weak


@pytest.mark.parametrize(
    "text",
    [
        "saans",
        "saans le rahe hain par kambal nahi hai",
        "khoon jama dene wali thand hai",
        "This jacket fits the man at the bus stop",
        "Sahab ka daura tha, driver ne bataya",
        "unke haath mein chot hai",
    ],
)
def test_weak_cue_sets_no_flag(text: str) -> None:
    found = cues([row(text)])
    assert found.red == () and found.weak and found.resp is None


def test_keyword_traps_from_the_eval_set_force_no_flag() -> None:
    traps = [item for item in EVALS if item["slice"] == "keyword_trap"]
    assert len(traps) == 6
    for item in traps:
        # Same rule as the eval runner: a keyword flag the row does not expect is a failure.
        assert set(cues([row(item["input"])]).red) <= set(item["expected"]["red_flags"]), item["id"]


@pytest.mark.parametrize(
    "reply,expected",
    [("Nahi", "no"), ("नहीं", "no"), ("nhi", "no"), ("Haan", "yes"), ("pata nahi", "unknown")],
)
def test_resp_answers(reply: str, expected: str) -> None:
    assert answer([row(reply, question="RESP")], None) == expected
    assert answer([row(reply)], ASKED) == expected
    # A typed reply only counts after the question was asked.
    assert answer([row(reply)], None) is None


def test_resp_buttons_web_prompt_and_whole_replies_only() -> None:
    assert answer([row("Nahi", question="RESP", answer="U")], None) == "unknown"
    prompt = "Kya vyakti jawab de rahe hain?"
    assert answer([row("Nahi", question=prompt)], None) == "no"
    other = "Is the person responsive?"
    assert answer([row(other, question=other)], None) is None
    assert answer([row("kambal nahi hai")], ASKED) is None
    assert answer([row("nahi", receivedAt="2026-12-17T09:59:00.000000Z")], ASKED) is None
    assert answer([row("Nahi", question="KIDS")], ASKED) is None
    # The latest answer wins.
    assert answer([row("Nahi", question="RESP"), row("Haan", question="RESP")], None) == "yes"


def test_no_answer_adds_unresponsive_and_yes_clears_the_weak_cue() -> None:
    rows = [row("saans le rahe hain")]
    assert cues(rows, ASKED).weak
    assert cues([*rows, row("Nahi", question="RESP")]).red == ("unresponsive",)
    clear = cues([*rows, row("Haan", question="RESP")])
    assert clear.red == () and not clear.weak
    unsure = cues([*rows, row("Pata nahi", question="RESP")])
    assert unsure.red == () and unsure.weak and unsure.resp == "unknown"
