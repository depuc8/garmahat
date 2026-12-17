"""Minimal straight-line ranking until T15. Offer IDs and pending index match T11."""

import logging
from datetime import datetime, timedelta
from decimal import Decimal
from math import asin, cos, radians, sin, sqrt

from pydantic.alias_generators import to_camel

from garmahat.adapters.dynamo import CaseRepository, encode
from garmahat.contracts import Offer, Ranking
from garmahat.domain.entities import Case
from garmahat.services.case import stamp


def distance(a: dict, b: dict) -> float:
    first, second = (radians(float(p["lat"])) for p in (a, b))
    delta = radians(float(a["lng"] - b["lng"]))
    h = sin((first - second) / 2) ** 2 + cos(first) * cos(second) * sin(delta / 2) ** 2
    return 12_742_000 * asin(sqrt(min(1, h)))


def nearest(repo: CaseRepository, case: Case, meta: dict) -> list[tuple[float, dict]]:
    candidates = []
    for row in repo.query(f"ONDUTY#{case.city_id}", "", index="GSI2"):
        # GSI membership may lag a shift change or a concurrent assignment.
        vol = repo.read_item(row["PK"])
        if (
            vol.get("onDuty")
            and vol.get("lastPos")
            and vol["cityId"] == case.city_id
            and vol["activeCount"] < vol["maxActive"]
        ):
            candidates.append((distance(meta["location"]["point"], vol["lastPos"]), vol))
    candidates.sort(key=lambda pair: (pair[0], pair[1]["volunteerId"]))
    return candidates[: int(meta["roundSize"])]


def offer_round(repo: CaseRepository, case: Case, meta: dict) -> None:
    logging.getLogger(__name__).info("Dispatch: stub caseId=%s", case.case_id)
    candidates = nearest(repo, case, meta)
    now = repo.clock.now()
    expires = now + timedelta(seconds=int(meta["offerTtlS"]))
    cid, epoch, number = case.case_id, case.dispatch_epoch, int(meta.get("round", 0)) + 1
    writes = []
    for rank, (meters, vol) in enumerate(candidates, 1):
        vid = vol["volunteerId"]
        age = now - datetime.fromisoformat(vol["lastPosAt"])
        mode = vol.get("travelMode", "WALKING").lower()
        seconds = round(meters / {"walking": 1.25, "two_wheeler": 6, "car": 7}[mode])
        ranking = Ranking(
            travel_time_s=seconds,
            distance_m=round(meters),
            travel_mode=mode,
            time_source="straight_line_fallback",
            position_age_s=max(0, int(age.total_seconds())),
            stale_penalty_s=0,
            effective_time_s=seconds,
            stock_fit=0,
            assignments_tonight=vol.get("tonightCount", 0),
        )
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
            rank=rank,
            ranking=ranking,
            sent_at=now,
            expires_at=expires,
            mode=case.mode,
        )
        fields = {to_camel(k): v for k, v in offer.model_dump(exclude_none=True).items()}
        fields.update(sentAt=stamp(now), expiresAt=stamp(expires))
        fields["ranking"] = {to_camel(k): v for k, v in fields["ranking"].items()}
        fields["ranking"]["stockFit"] = Decimal(0)
        # A duty/capacity change after ranking aborts this entire round.
        writes.append(
            {
                "ConditionCheck": {
                    "TableName": repo.table,
                    "Key": encode({"PK": f"VOL#{vid}", "SK": "META"}),
                    "ConditionExpression": "cityId = :city AND onDuty = :yes AND activeCount < maxActive",
                    "ExpressionAttributeValues": encode({":city": case.city_id, ":yes": True}),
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
