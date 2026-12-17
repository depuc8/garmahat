"""Deterministic TRI-4 rules. Time and weather are explicit inputs."""

from bisect import bisect_left, bisect_right

from garmahat.contracts import Inputs, Person, ScoreBreakdown
from garmahat.domain.keywords import Triage

EXPOSURE = {"no_blanket": 8, "wet": 6, "lying_on_ground": 3, "no_overhead_cover": 3}


def _weight(person: Person, alone: bool) -> int:
    if person.age_group in ("infant", "child"):
        return 40
    impaired = {"sick", "injured", "disabled"}.intersection(person.conditions)
    if person.age_group == "elderly" or impaired:
        return 30
    if alone and person.sex == "female" and "with_children" not in person.conditions:
        return 25
    return 20 if person.age_group == "unknown" else 15


def score(triage: Triage, inputs: Inputs, *, override: str | None = None) -> ScoreBreakdown:
    facts = triage.facts
    count = facts.people_count if facts.people else 1
    highest = max((_weight(p, count == 1) for p in facts.people), default=20)
    vulnerability = min(40, highest + 5 * min(2, count - 1))
    cold = (30, 22, 14, 6, 0)[bisect_left((4, 8, 12, 16), inputs.apparent_temperature_c)]
    exposure = sum(EXPOSURE.get(c, 0) for c in {c for p in facts.people for c in p.conditions})
    waiting = min(10, 2 * ((inputs.minutes_unassigned or 0) // 10))
    total = vulnerability + cold + exposure + waiting
    level = ("LOW", "MEDIUM", "HIGH", "CRITICAL")[bisect_right((35, 55, 75), total)]
    reason = "score"
    if facts.medical_red_flags:
        level, reason = "CRITICAL", "red_flag"
    elif override is not None:
        level, reason = override, "coordinator_override"
    elif (triage.ask_resp or triage.review_audio) and total < 55:
        level, reason = "HIGH", "fallback_floor"
    return ScoreBreakdown(
        vulnerability=vulnerability,
        cold=cold,
        exposure=exposure,
        waiting=waiting,
        score=total,
        level=level,
        level_reason=reason,
        red_flags=facts.medical_red_flags,
        rules_version="score/1.0.0",
        inputs=inputs,
    )
