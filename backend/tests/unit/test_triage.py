import pytest

from garmahat.contracts import Inputs, Person
from garmahat.domain.keywords import scan
from garmahat.domain.score import score
from garmahat.testing.clock import FakeClock


def weather(c: float = 19, minutes: int = 0) -> Inputs:
    return Inputs(
        apparent_temperature_c=c, minutes_unassigned=minutes, weather_observed_at=FakeClock().now()
    )


STRONG = {
    "breathing_difficulty": "sans bilkul nhi le rahi|saans dheemi|not very breathing|सांस नहीं|साँस बहुत धीमी",
    "unresponsive": "behosh|बेहोश|hil nahi rahe|हिल नहीं रहे|UNCONSCIOUS!|hosh nahi|jaag nhi rahi",
    "seizure": "mirgi|daura pad raha|seizure|दौरा पड़ रहा",
    "bleeding_or_injury": "khoon beh raha|bleeding very heavily|खून बह रहा",
    "shivering_stopped": "kaanpna band|कांपना बंद",
    "child_alone": "bachcha akela|child alone|बच्चा अकेला",
}
WEAK = "saans le rahe hain|daura|it fits|khoon jama dene wali thand|chot|सांस ले रहे हैं|दौरा|खून|चोट|sans bahut very nahi"


@pytest.mark.parametrize("flag,phrases", STRONG.items())
def test_strong(phrases: str, flag: str) -> None:
    for phrase in phrases.split("|"):
        triage = scan(phrase)
        assert triage.facts.medical_red_flags == [flag], phrase
        assert not triage.ask_resp
        assert score(triage, weather(), override="LOW").level == "CRITICAL"


@pytest.mark.parametrize("text", WEAK.split("|"))
def test_weak(text: str) -> None:
    triage = scan(text, scan("old").facts)
    assert triage.ask_resp and triage.facts.follow_up_question == "RESP"
    assert not triage.facts.medical_red_flags
    assert score(triage, weather()).level == "HIGH"
    answer = scan("Nahi", triage.facts, answering_resp=True)
    assert answer.facts.medical_red_flags == ["unresponsive"]


def test_boundaries_and_defaults() -> None:
    triage = scan("benefits unconsciousness behoshi saansaar खूनखराबा बेहोशी सांसें")
    assert not triage.ask_resp and not triage.facts.medical_red_flags
    assert triage.review_audio and triage.flags == ("NEEDS_REVIEW",)
    assert score(scan(""), weather()).level_reason == "fallback_floor"
    assert scan("दो बच्चे बारिश").facts.people_count == 2
    assert scan("mahila", language="hi-Latn").facts.people[0].sex == "female"


def test_scoring_example_and_flags() -> None:
    triage = scan("buzurg kambal nahi footpath", language="hi-Latn")
    triage.facts.people[0].sex = "male"
    s = score(triage, weather(6.4))
    assert (s.vulnerability, s.cold, s.exposure, s.waiting) == (30, 22, 11, 0)
    assert (s.score, s.level) == (63, "HIGH")
    assert score(triage, weather(6.4), override="LOW").level == "LOW"
    triage.facts.medical_red_flags = ["confused"]
    assert score(scan("behosh", triage.facts), weather()).red_flags == ["confused", "unresponsive"]


def test_components_and_thresholds() -> None:
    triage = scan("woman")
    assert score(triage, weather()).vulnerability == 25
    assert [score(triage, weather(c)).cold for c in (4, 8, 12, 16, 17)] == [30, 22, 14, 6, 0]
    assert [score(triage, weather(17, m)).waiting for m in (9, 10, 49, 60)] == [0, 2, 8, 10]
    levels = [score(triage, weather(c, m)).level for c, m in [(17, 0), (17, 50), (4, 0)]]
    assert levels == ["LOW", "MEDIUM", "HIGH"]
    triage.facts.people_count = 4
    triage.facts.people *= 2
    assert score(triage, weather()).vulnerability == 25
    triage.facts.people.append(Person(age_group="adult", sex="unknown", conditions=["wet", "sick"]))
    exposure = ["wet", "no_blanket", "lying_on_ground", "no_overhead_cover"]
    triage.facts.people[0].conditions = exposure
    s = score(triage, weather(4, 60))
    assert (s.vulnerability, s.exposure, s.score, s.level) == (40, 20, 100, "CRITICAL")
    triage.facts.people = []
    assert score(triage, weather()).vulnerability == 20


def test_walkthrough_race_report_is_high_on_the_stub() -> None:
    # tools/scenario/s2.py TEXT: shot 3 needs two first-round offers, which only HIGH or above sends.
    text = "do buzurg log station ke bahar footpath par lete hain, baarish mein bheeg gaye, kambal nahi hai, kaanp rahe hain"
    for celsius in (4, 10, 15):
        result = score(scan(text), weather(celsius))
        assert result.level in ("HIGH", "CRITICAL"), (celsius, result.score)
        assert not result.red_flags
