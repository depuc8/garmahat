"""Refresh urgency for unassigned cases and retire overdue pending offers."""

import logging
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta

from boto3.dynamodb.types import TypeDeserializer
from ulid import ULID

from garmahat.adapters.dynamo import CaseRepository, ConditionFailed, encode
from garmahat.contracts import TriageRecord
from garmahat.domain.case_transitions import UNASSIGNED
from garmahat.domain.entities import Case
from garmahat.domain.keywords import Triage
from garmahat.domain.score import score
from garmahat.services.case import stamp
from garmahat.services.offers import OfferService, offer_key
from garmahat.services.score_inputs import score_inputs

LOG = logging.getLogger(__name__)
LEVELS = ("CRITICAL", "HIGH", "MEDIUM", "LOW")


def _index_keys(
    repo: CaseRepository, index: str, condition: str, values: dict, projection: str
) -> Iterator[dict]:
    pages = repo.client.get_paginator("scan").paginate(
        TableName=repo.table,
        IndexName=index,
        FilterExpression=condition,
        ExpressionAttributeValues=encode(values),
        ProjectionExpression=projection,
    )
    decoder = TypeDeserializer()
    for page in pages:
        for item in page["Items"]:
            yield {k: decoder.deserialize(v) for k, v in item.items()}


def _rescore_case(repo: CaseRepository, case_id: str, now: datetime) -> bool:
    meta = repo.read(case_id)
    if (
        meta.get("mode") != "real"
        or meta["state"] not in UNASSIGNED
        or meta.get("activeAssignment") is not None
        or meta.get("assignedVolunteerId") is not None
        or not (version := meta.get("triageVersion"))
    ):
        return False

    case = Case.model_validate(meta)
    record = TriageRecord.model_validate(repo.read(case_id, f"TRIAGE#{version}")["record"])
    previous = record.score_breakdown
    facts = record.output.model_copy(
        update={
            "medical_red_flags": sorted(
                {*record.output.medical_red_flags, *meta.get("redFlags", [])}
            )
        }
    )
    override = previous.level if previous.level_reason == "coordinator_override" else None
    triage = Triage(facts, False, previous.level_reason == "fallback_floor", ())
    inputs, _ = score_inputs(repo, case, now)
    result = score(triage, inputs, override=override)

    stored_level = meta.get("urgencyLevel")
    old_level = stored_level or previous.level
    raised = LEVELS.index(result.level) < LEVELS.index(old_level)
    if not raised and result.score == meta.get("urgencyScore"):
        return False

    rank = LEVELS.index(result.level if raised else old_level) + 1
    changes = {
        "urgencyScore": result.score,
        "GSI1SK": f"{0 if case.state == 'ESCALATED' else rank}#{stamp(case.created_at)}",
    }
    guard = " AND attribute_not_exists(urgencyLevel)"
    params = {}
    if stored_level is not None:
        guard = " AND urgencyLevel = :oldLevel"
        params[":oldLevel"] = stored_level

    events = []
    if raised:
        changes.update(
            urgencyLevel=result.level, queueRank=rank, medicalFlag=bool(facts.medical_red_flags)
        )
        at = stamp(now)
        events.append(
            repo.put(
                f"CASE#{case_id}",
                f"EVT#{at}#{ULID()}",
                at=at,
                actor="system",
                action="case.rescored",
                fromLevel=old_level,
                toLevel=result.level,
            )
        )
    try:
        repo.commit(repo.update(case, changes, guard, bump_event_seq=raised, **params), *events)
    except ConditionFailed:
        return False
    return raised


def _expire_stale(repo: CaseRepository, now: datetime, metric: Callable[[int], None]) -> None:
    cutoff = now - timedelta(seconds=60)
    keys = _index_keys(repo, "GSI4", "expiresAt < :cutoff", {":cutoff": stamp(cutoff)}, "PK, SK")
    rounds = {(row["PK"], *row["SK"].split("#")[1:3]) for row in keys}
    offers = OfferService(repo)
    for pk, epoch, round_no in sorted(rounds):
        # T11 takes an inclusive cutoff. The safety net is strictly more than 60 seconds late.
        result = offers.expire_round(
            pk.removeprefix("CASE#"), int(epoch), int(round_no), cutoff - timedelta(microseconds=1)
        )
        for notice in result.expired:
            expires_at = repo.read_item(*offer_key(notice.offer_id))["expiresAt"]
            lateness = (repo.clock.now() - datetime.fromisoformat(expires_at)) // timedelta(
                milliseconds=1
            )
            LOG.info("offer.expired_late offerId=%s latenessMs=%d", notice.offer_id, lateness)
            metric(lateness)


def sweep(
    repo: CaseRepository, signal: Callable[[str], None], metric: Callable[[int], None]
) -> None:
    now = repo.clock.now()
    cases = _index_keys(repo, "GSI1", "begins_with(GSI1PK, :open)", {":open": "OPEN#"}, "PK")
    # Read all index keys before changing their rank, then validate against the base table.
    for pk in sorted({row["PK"] for row in cases}):
        cid = pk.removeprefix("CASE#")
        if _rescore_case(repo, cid, now):
            signal(cid)
    _expire_stale(repo, now, metric)
