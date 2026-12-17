"""Admission and distance decisions on a snapshot of the city's shelters."""

from collections.abc import Iterable
from datetime import datetime, timedelta

from garmahat.contracts import Person
from garmahat.services.routing import distance


def compatible(admits: list[str], people: list[Person]) -> tuple[bool, str]:
    """Use the city's admission flags. Only unrestricted sites can take unknowns."""
    if "any" in admits:
        return True, "ANY"
    if not people or any(p.sex == "unknown" for p in people):
        return False, "UNKNOWN_SEX"
    adults = [p for p in people if p.age_group in {"adult", "elderly"}]
    children = [p for p in people if p.age_group in {"infant", "child"}]
    if not adults or len(adults) + len(children) != len(people):
        return False, "UNCONFIRMED_ADULT"
    if "family" in admits and (children or any("with_children" in p.conditions for p in adults)):
        return True, "FAMILY"
    if "female" in admits and all(p.sex == "female" for p in adults):
        return True, "WOMEN"
    if "male" in admits and all(p.sex == "male" for p in people):
        return True, "MEN"
    # No explicit eligibility for assisted admission in the triage facts.
    return False, "ADMISSION_RESTRICTED"


def fresh(updated_at: str | None, now: datetime) -> bool:
    if not updated_at:
        return False
    try:
        age = now - datetime.fromisoformat(updated_at)
    except (ValueError, TypeError):
        return False
    return timedelta(0) <= age <= timedelta(hours=4)


def recommend(
    shelters: Iterable[dict],
    point: dict,
    people: list[Person],
    people_count: int,
    rules: dict[str, list[str]],
    now: datetime,
    radius_m: int = 5000,
) -> str | None:
    candidates = []
    for site in shelters:
        beds = site.get("freeBeds") or 0
        if (
            not site.get("active")
            or beds < people_count
            or not fresh(site.get("bedsUpdatedAt"), now)
        ):
            continue
        admits = rules.get(site["type"], [])
        # Triage can describe fewer individuals than the reported total.
        if len(people) < people_count and "any" not in admits:
            continue
        if not compatible(admits, people)[0]:
            continue
        meters = distance(point, site["location"])
        if meters <= radius_m:
            candidates.append((meters, -beds, site["id"]))
    return min(candidates)[2] if candidates else None
