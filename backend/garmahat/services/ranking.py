"""Dispatch rules use a snapshot of the clock, case, route and volunteer data."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import NamedTuple

from garmahat.contracts import Need, Ranking
from garmahat.services.routing import MODES, Route


@dataclass(frozen=True)
class Round:
    number: int
    size: int
    ttl: int
    radius: int
    max_travel: int
    escalated: bool


def next_round(meta: dict, config: dict) -> Round:
    number = int(meta.get("round", 0)) + 1
    escalated = meta["state"] == "ESCALATED"
    level = config["levels"][meta["urgencyLevel"]]
    radii = config["radiiM"]
    step = len(radii) - 1 if escalated else min(number - 1, len(radii) - 2)
    # The case timer already includes the city's timerScale and any expiry override.
    ttl = round(level["ttlS"] * int(meta.get("offerTtlS", 240)) / 240)
    limit = int(meta.get("maxTravelS", 1500))
    return Round(
        number,
        min(45, level["count"] + step),
        max(1, ttl),
        radii[step],
        round(limit * 1.5) if escalated else limit,
        escalated,
    )


def stock_required(needs: list[Need]) -> dict[str, int]:
    required = {}
    for need in needs:
        if need.item not in {"shelter_bed", "medical_help"}:
            required[need.item] = required.get(need.item, 0) + need.quantity
    return required


def eligible(vol: dict, city: str, required: dict[str, int]) -> bool:
    return bool(
        vol.get("onDuty")
        and vol.get("cityId") == city
        and vol["activeCount"] < vol["maxActive"]
        and vol.get("lastPos")
        and vol.get("lastPosAt")
        and vol.get("travelMode", "WALKING").lower() in MODES
        and all(vol.get("bag", {}).get(item, 0) > 0 for item in required)
    )


def recent_skips(offers: Iterable[dict], now: datetime) -> set[str]:
    cutoff = now - timedelta(minutes=30)
    timestamps = {"PASSED": "respondedAt", "EXPIRED": "expiresAt"}
    return {
        offer["volunteerId"]
        for offer in offers
        if (key := timestamps.get(offer["state"])) and datetime.fromisoformat(offer[key]) > cutoff
    }


class Candidate(NamedTuple):
    volunteer_id: str
    ranking: Ranking

    def sort_key(self) -> tuple:
        r = self.ranking
        return (
            r.time_bucket,
            -r.stock_fit,
            r.assignments_tonight,
            r.effective_time_s,
            self.volunteer_id,
        )


def rank(
    vol: dict,
    required: dict[str, int],
    route: Route,
    plan: Round,
    now: datetime,
    penalty: int,
    override: bool,
) -> Candidate:
    age = max(0, int((now - datetime.fromisoformat(vol["lastPosAt"])).total_seconds()))
    stale = penalty if age > 1200 else 0
    covered = sum(min(vol["bag"][item], qty) for item, qty in required.items())
    ranking = Ranking(
        travel_time_s=route.seconds,
        distance_m=route.meters,
        travel_mode=vol.get("travelMode", "WALKING").lower(),
        time_source=route.source,
        position_age_s=age,
        stale_penalty_s=stale,
        effective_time_s=route.seconds + stale,
        time_bucket=(route.seconds + stale) // 120,
        stock_fit=covered / sum(required.values()) if required else 1,
        items_covered=sorted(required),
        assignments_tonight=vol.get("tonightCount", 0),
        max_travel_s=plan.max_travel,
        escalated=plan.escalated,
        recent_pass_override=override,
    )
    return Candidate(vol["volunteerId"], ranking)
