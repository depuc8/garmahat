"""Rank a city snapshot and atomically open or retire one dispatch round."""

import json
import os
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from decimal import Decimal

import boto3
from botocore.config import Config
from pydantic.alias_generators import to_camel

from garmahat.adapters.dynamo import CaseRepository, encode
from garmahat.contracts import Offer, Ranking
from garmahat.domain.entities import Case
from garmahat.services.case import stamp
from garmahat.services.ranking import (
    Candidate,
    eligible,
    next_round,
    rank,
    recent_skips,
    stock_required,
)
from garmahat.services.routing import (
    MAX_ORIGINS,
    LocationRouteMatrix,
    RouteMatrix,
    StraightLineMatrix,
    distance,
)

DEFAULTS = {
    "matrix": "straight",
    "speedsMps": {"walking": 1.25, "two_wheeler": 6, "car": 7},
    "stalePenaltyS": 300,
    "radiiM": [4000, 8000, 12000, 18000],
    "levels": {
        "CRITICAL": {"count": 3, "ttlS": 120},
        "HIGH": {"count": 2, "ttlS": 240},
        "MEDIUM": {"count": 1, "ttlS": 240},
        "LOW": {"count": 1, "ttlS": 240},
    },
}


def settings() -> dict:
    return json.loads(os.environ["ROUTING"]) if "ROUTING" in os.environ else DEFAULTS


def route_matrix(config: dict) -> RouteMatrix:
    straight = StraightLineMatrix(config["speedsMps"])
    if config["matrix"] == "straight":
        return straight
    client = boto3.client(
        "geo-routes", config=Config(connect_timeout=1, read_timeout=3, retries={"max_attempts": 0})
    )
    return LocationRouteMatrix(client, straight)


def nearest(
    repo: CaseRepository, case: Case, meta: dict, *, matrix: RouteMatrix | None = None
) -> list[Candidate]:
    config = settings()
    plan = next_round(meta, config)
    target = meta["location"]["point"]
    required = stock_required(case.needs)
    now = repo.clock.now()
    skipped = recent_skips(repo.query(f"CASE#{case.case_id}", "OFFER#"), now)
    groups = {False: defaultdict(list), True: defaultdict(list)}
    for row in repo.query(f"ONDUTY#{case.city_id}", "", index="GSI2"):
        # GSI membership may lag a shift change or a concurrent assignment.
        vol = repo.read_item(row["PK"])
        if not eligible(vol, case.city_id, required):
            continue
        meters = distance(target, vol["lastPos"])
        if meters <= plan.radius:
            mode = vol.get("travelMode", "WALKING").lower()
            groups[vol["volunteerId"] in skipped][mode].append((meters, vol))

    router = matrix or route_matrix(config)

    def by_mode(mode: str, rows: list, override: bool) -> list[Candidate]:
        rows.sort(key=lambda pair: (pair[0], pair[1]["volunteerId"]))
        vols = [vol for _, vol in rows[:MAX_ORIGINS]]
        routes = router.routes(mode, [v["lastPos"] for v in vols], target)
        return [
            rank(v, required, route, plan, now, config["stalePenaltyS"], override)
            for v, route in zip(vols, routes, strict=True)
            if route.seconds <= plan.max_travel
        ]

    # DSP-11 applies only when even the last unskipped mode has no reachable volunteer.
    with ThreadPoolExecutor(max_workers=3) as pool:
        for override, modes in groups.items():
            jobs = [pool.submit(by_mode, mode, rows, override) for mode, rows in modes.items()]
            ranked = [candidate for job in jobs for candidate in job.result()]
            if ranked:
                return sorted(ranked, key=Candidate.sort_key)
    return []


def offer_fields(offer: Offer, volunteer: dict) -> dict:
    fields = {to_camel(k): v for k, v in offer.model_dump(exclude_none=True).items()}
    fields.update(sentAt=stamp(offer.sent_at), expiresAt=stamp(offer.expires_at))
    fields["ranking"] = {to_camel(k): v for k, v in fields["ranking"].items()}
    fields["ranking"]["stockFit"] = Decimal(str(offer.ranking.stock_fit))
    # First name only, for the dashboard's offers panel (no phone, no surname).
    if full := str(volunteer.get("name") or "").split():
        fields["volunteerName"] = full[0]
    return fields


def manual_offer(case: dict, vol: dict, now: datetime) -> dict:
    """Estimate travel without applying automatic eligibility, radius or skip filters."""
    cid, epoch, vid = case["caseId"], case["dispatchEpoch"], vol["volunteerId"]
    mode = vol.get("travelMode", "walking").lower()
    point = (case.get("location") or {}).get("point")
    # Use the dispatch travel budget when neither a route nor a position is available.
    seconds, meters, age = int(case.get("maxTravelS", 1500)), None, 0
    if point and vol.get("lastPos"):
        matrix = StraightLineMatrix(settings()["speedsMps"])
        route = matrix.routes(mode, [vol["lastPos"]], point)[0]
        seconds, meters = route.seconds, route.meters
        if vol.get("lastPosAt"):
            age = max(0, int((now - datetime.fromisoformat(vol["lastPosAt"])).total_seconds()))
    required = stock_required(Case.model_validate(case).needs)
    bag = vol.get("bag", {})
    covered = sum(min(bag.get(k, 0), qty) for k, qty in required.items())
    ranking = Ranking(
        travel_time_s=seconds,
        distance_m=meters,
        travel_mode=mode,
        time_source="straight_line_fallback",
        position_age_s=age,
        stale_penalty_s=0,
        effective_time_s=seconds,
        assignments_tonight=vol.get("tonightCount", 0),
        stock_fit=covered / sum(required.values()) if required else 1,
        items_covered=sorted(k for k in required if bag.get(k, 0)),
        escalated=case["state"] == "ESCALATED",
    )
    offer = Offer(
        offer_id=f"{cid}.{epoch}.0.{vid}",
        case_id=cid,
        short_ref=case["shortRef"],
        city_id=case["cityId"],
        volunteer_id=vid,
        dispatch_epoch=epoch,
        round=0,
        kind="manual",
        state="PENDING",
        rank=0,
        ranking=ranking,
        sent_at=now,
        expires_at=now + timedelta(seconds=60),
        mode="real",
    )
    return offer_fields(offer, vol)


def offer_round(repo: CaseRepository, case: Case, meta: dict) -> None:
    plan = next_round(meta, settings())
    candidates = nearest(repo, case, meta)
    now = repo.clock.now()
    expires = now + timedelta(seconds=plan.ttl)
    cid, epoch, number = case.case_id, case.dispatch_epoch, plan.number
    writes = []
    for rank_no, (vid, ranking) in enumerate(candidates[: plan.size], 1):
        offer = Offer(
            offer_id=f"{cid}.{epoch}.{number}.{vid}",
            case_id=cid,
            short_ref=case.short_ref,
            city_id=case.city_id,
            volunteer_id=vid,
            dispatch_epoch=epoch,
            round=number,
            kind="auto",
            state="PENDING",
            rank=rank_no,
            ranking=ranking,
            sent_at=now,
            expires_at=expires,
            mode=case.mode,
        )
        fields = offer_fields(offer, repo.read_item(f"VOL#{vid}"))
        guard = "cityId = :city AND onDuty = :yes AND activeCount < maxActive"
        values = {":city": case.city_id, ":yes": True}
        names = {}
        for i, item in enumerate(ranking.items_covered or []):
            names[f"#i{i}"] = item
            guard += f" AND bag.#i{i} > :zero"
            values[":zero"] = 0
        writes.append(
            {
                "ConditionCheck": {
                    "TableName": repo.table,
                    "Key": encode({"PK": f"VOL#{vid}", "SK": "META"}),
                    "ConditionExpression": guard,
                    "ExpressionAttributeValues": encode(values),
                    **({"ExpressionAttributeNames": names} if names else {}),
                }
            }
        )
        writes.append(
            repo.put(
                f"CASE#{cid}",
                f"OFFER#{epoch}#{number}#{vid}",
                GSI4PK=f"VOLPENDING#{vid}",
                GSI4SK=stamp(expires),
                **fields,
            )
        )
    changes = {"state": case.state, "updatedAt": stamp(now)}
    if writes:
        changes.update(round=number, roundUntil=stamp(expires), noVolunteerUntil=None)
        if "escalateAt" not in meta:
            changes["escalateAt"] = stamp(now + timedelta(seconds=int(meta["dispatchLadderS"])))
    else:
        changes["noVolunteerUntil"] = stamp(now + timedelta(seconds=int(meta["noVolunteerS"])))
    repo.commit(repo.update(case, changes), *writes)


def expire_round(repo: CaseRepository, case: Case, meta: dict) -> None:
    """Retire the round atomically. A concurrent claim or pass forces a fresh decision."""
    now = stamp(repo.clock.now())
    writes = []
    prefix = f"OFFER#{case.dispatch_epoch}#{meta['round']}#"
    for offer in repo.query(f"CASE#{case.case_id}", prefix):
        if offer["state"] != "PENDING":
            continue
        writes.append(
            {
                "Update": {
                    "TableName": repo.table,
                    "Key": encode({"PK": offer["PK"], "SK": offer["SK"]}),
                    "ConditionExpression": "#s = :pending AND expiresAt <= :now",
                    "UpdateExpression": "SET #s = :expired REMOVE GSI4PK, GSI4SK",
                    "ExpressionAttributeNames": {"#s": "state"},
                    "ExpressionAttributeValues": encode(
                        {":pending": "PENDING", ":expired": "EXPIRED", ":now": now}
                    ),
                }
            }
        )
    repo.commit(repo.update(case, {"state": case.state, "roundUntil": None}), *writes)
