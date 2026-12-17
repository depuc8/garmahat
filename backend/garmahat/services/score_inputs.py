"""Shared weather and wait inputs for intake scoring and periodic rescoring."""

from datetime import datetime

from garmahat.adapters.dynamo import CaseRepository
from garmahat.contracts import Inputs
from garmahat.domain.entities import Case


def score_inputs(repo: CaseRepository, case: Case, now: datetime) -> tuple[Inputs, str | None]:
    weather = min(
        repo.query(f"CITY#{case.city_id}", "WX#"), key=lambda r: r["apparentC"], default={}
    )
    return Inputs(
        apparent_temperature_c=weather.get("apparentC", 8),
        weather_observed_at=weather.get("observedAt", now),
        weather_source="city_worst_case" if weather else "default",
        minutes_unassigned=max(0, int((now - case.created_at).total_seconds() / 60)),
    ), weather.get("SK")
