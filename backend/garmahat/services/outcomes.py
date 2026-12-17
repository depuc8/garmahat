"""Companion writes for the ON_SITE to RESOLVED case transition."""

import logging

from ulid import ULID

from garmahat.adapters.dynamo import CaseRepository, encode
from garmahat.contracts import EventEnvelope, Need, Outcome, Shelter
from garmahat.domain.entities import Case
from garmahat.services.case import CaseService, stamp
from garmahat.services.ranking import stock_required

log = logging.getLogger(__name__)


class MissingDetails(ValueError):
    """A chat tap alone cannot supply the required outcome fields."""


def shelter_details(repo: CaseRepository, meta: dict, shelter_id: str | None) -> Shelter:
    if not shelter_id:
        raise MissingDetails
    if version := meta.get("triageVersion"):
        triage = repo.read(meta["caseId"], f"TRIAGE#{version}")
        people = triage["record"]["output"]["people_count"]
    else:
        people = next(
            (n["quantity"] for n in meta.get("needs", []) if n["item"] == "shelter_bed"), None
        )
    if not people:
        raise MissingDetails
    return Shelter(shelter_id=shelter_id, people=people)


def reported_items(case: Case, codes: list[str], items: list[dict] | None) -> dict[str, int]:
    if "ITEMS_GIVEN" not in codes:
        if len(codes) != 1 or items:
            raise ValueError("Expected a single non-delivery outcome")
        return {}
    needs = case.needs if items is None else [Need.model_validate(i) for i in items]
    quantities = stock_required(needs)
    if items and any(n.item not in quantities for n in needs):
        raise ValueError("Expected bag items")
    if not quantities:
        raise MissingDetails
    return quantities


def complete(
    repo: CaseRepository, case: Case, row: dict, outcome: Outcome, *, fallback: bool
) -> None:
    cid, vid = case.case_id, outcome.volunteer_id
    at = stamp(outcome.recorded_at)
    assignment = {
        "Update": {
            "TableName": repo.table,
            "Key": encode({"PK": row["PK"], "SK": row["SK"]}),
            "UpdateExpression": "SET #outcome=:outcome, completedAt=:at",
            "ConditionExpression": "volunteerId=:v AND attribute_not_exists(completedAt)"
            " AND attribute_not_exists(releasedAt)",
            "ExpressionAttributeNames": {"#outcome": "outcome"},
            "ExpressionAttributeValues": encode(
                {
                    ":v": vid,
                    ":at": at,
                    ":outcome": outcome.model_dump(mode="json", exclude_none=True),
                }
            ),
        }
    }
    pk = f"VOL#{vid}"
    bag = repo.read_item(pk).get("bag", {}) if outcome.items_given else {}
    sets = ["activeCount=activeCount - :one"]
    related = []
    if outcome.shelter and row.get("recommendedShelterId") == outcome.shelter.shelter_id:
        sid = outcome.shelter.shelter_id
        if repo.read_item("SHELTER#" + sid).get("caretakerParty"):
            sets = ["escortCaseId=:cid"]
            related.append(
                repo.put(
                    f"CASE#{cid}",
                    "ARRIVAL#" + sid,
                    state="NOTIFIED",
                    people=outcome.shelter.people,
                    volunteerId=vid,
                )
            )
    guards = ["activeCaseId=:cid", "activeCount>=:one"]
    values = {":cid": cid, ":one": 1}
    names = {}
    mismatch = False
    for i, entry in enumerate(outcome.items_given or []):
        item = entry.item
        available = int(bag.get(item, 0))
        qty = min(available, entry.quantity) if fallback else entry.quantity
        mismatch |= qty < entry.quantity
        path = f"bag.#i{i}"
        names[f"#i{i}"] = item
        # Pin each observed balance so a concurrent refill cannot stale the ledger.
        if item in bag:
            guards.append(f"{path}=:was{i}")
            values[f":was{i}"] = available
        else:
            guards.append(f"attribute_not_exists({path})")
        if qty:
            sets.append(f"{path}={path} - :q{i}")
            guards.append(f"{path}>=:q{i}")
            values[f":q{i}"] = qty
        related.append(
            repo.put(
                f"HOLDER#{pk}",
                f"LEDGER#{at}#{ULID()}",
                at=at,
                item=item,
                qty=-qty,
                reason="DELIVERY",
                ref=cid,
                actor=vid,
                balanceAfter=available - qty,
            )
        )
    volunteer = {
        "Update": {
            "TableName": repo.table,
            "Key": encode({"PK": pk, "SK": "META"}),
            "UpdateExpression": "SET " + ", ".join(sets) + " REMOVE activeCaseId",
            "ConditionExpression": " AND ".join(guards),
            "ExpressionAttributeValues": encode(values),
            **({"ExpressionAttributeNames": names} if names else {}),
        }
    }
    event = EventEnvelope(
        spec_version="1.0",
        event_id=str(ULID()),
        type="case.resolved",
        occurred_at=outcome.recorded_at,
        source="volunteer",
        mode="real",
        city_id=case.city_id,
        actor={"type": "volunteer", "ref": vid},
        correlation={"case_id": cid},
        idempotency_key=row["offerId"] + ":resolved",
        payload={"case_id": cid},
    )
    CaseService(repo).transition(
        case,
        event,
        "RESOLVED",
        outcome=outcome,
        stock_mismatch=mismatch,
        related=(assignment, volunteer, *related),
    )
    log.info("case.resolved caseId=%s volunteerId=%s", cid, vid)
    log.info("outcome.recorded caseId=%s volunteerId=%s", cid, vid)
