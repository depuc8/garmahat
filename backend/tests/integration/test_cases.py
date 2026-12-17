from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from botocore.client import BaseClient

from garmahat.adapters.dynamo import CaseRepository, ConditionFailed, encode
from garmahat.contracts import EventEnvelope, Outcome
from garmahat.services.case import CaseService
from garmahat.testing.clock import FakeClock

pytestmark = pytest.mark.ddb
NIGHT = "2026-12-17"


@pytest.fixture
def service(ddb: BaseClient) -> Iterator[CaseService]:
    table = f"cases-{uuid4().hex}"
    ddb.create_table(
        TableName=table,
        BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[{"AttributeName": k, "AttributeType": "S"} for k in ("PK", "SK")],
        KeySchema=[
            {"AttributeName": "PK", "KeyType": "HASH"},
            {"AttributeName": "SK", "KeyType": "RANGE"},
        ],
    )
    try:
        yield CaseService(CaseRepository(ddb, table, FakeClock()))
    finally:
        ddb.delete_table(TableName=table)


def event(n: int, actor: str = "system") -> EventEnvelope:
    return EventEnvelope(
        spec_version="1.0",
        event_id=f"{n:026}",
        type="case.state_changed",
        occurred_at=FakeClock().now(),
        source="test",
        mode="real",
        city_id="patna",
        correlation={},
        idempotency_key=str(n),
        actor={"type": actor, "ref": "v1"},
        payload={},
    )


def test_race(service: CaseService) -> None:
    repo = service.repo
    case = service.create("a", event(1), night=NIGHT, awaiting="CONTENT")
    assert case.short_ref == "GM-0001" and case.awaiting == "CONTENT"
    assert service.create("a", event(1), night=NIGHT) == case
    with ThreadPoolExecutor(2) as pool:
        results = [pool.submit(service.transition, case, event(n), "DISPATCHING") for n in (2, 3)]
    assert sum(isinstance(r.exception(), ConditionFailed) for r in results) == 1
    winner = next(i for i, r in enumerate(results, 2) if not r.exception())
    repo.clock.sleep(601)
    updated = service.transition(case, event(winner), "DISPATCHING")
    assert (updated.version, updated.event_seq, updated.state) == (2, 2, "DISPATCHING")
    assert service.transition(updated, event(4)).event_seq == 3
    assert service.transition(case, event(winner), "DISPATCHING").event_seq == 3
    with pytest.raises(ConditionFailed):
        service.transition(updated, event(5), "ESCALATED")
    rows = repo.client.query(
        TableName=repo.table,
        KeyConditionExpression="PK = :pk AND begins_with(SK,:sk)",
        ExpressionAttributeValues=encode({":pk": "CASE#a", ":sk": "EVT#"}),
    )
    assert rows["Count"] == 3


def test_closing(service: CaseService) -> None:
    a = service.create("a", event(1), night=NIGHT, awaiting="LOCATION")
    with pytest.raises(ValueError, match="location"):
        service.transition(a, event(8), "DISPATCHING")
    b = service.create("b", event(2), night=NIGHT)
    coordinator = event(3, "coordinator")
    for target in ("RESOLVED", "CANCELLED", "MERGED"):
        with pytest.raises(ValueError):
            service.transition(a, coordinator, target)
    merged = service.transition(a, coordinator, "MERGED", survivor=b)
    assert merged.merged_into == "b" and merged.closed_at
    b = service.repo.get("b")
    assert b.reporter_count == b.event_seq == 2
    service.repo.clock.sleep(600.1)
    with pytest.raises(ConditionFailed):
        service.transition(b, event(4, "reporter"), "CANCELLED")
    closed = service.transition(b, event(5, "coordinator"), "CANCELLED", reason="FALSE_REPORT")
    assert closed.cancel_reason == "FALSE_REPORT" and closed.closed_at
    assert "GSI1PK" not in service.repo.read("b")


@pytest.mark.parametrize("seconds", [21599.9, 21600])
def test_resolve_and_reopen(service: CaseService, seconds: float) -> None:
    repo = service.repo
    case = service.create("x", event(1), night=NIGHT)
    case = service.transition(case, event(2), "DISPATCHING")
    for n, target in enumerate(("ASSIGNED", "ON_SITE"), 3):
        writes = (repo.put("companion", target),)
        case = service.transition(case, event(n, "volunteer"), target, related=writes)
    related = (repo.put("companion", "RESOLVED"),)
    with pytest.raises(ValueError, match="outcome"):
        service.transition(case, event(5, "coordinator"), "RESOLVED", related=related)
    outcome = Outcome(
        case_id="x",
        volunteer_id="v1",
        dispatch_epoch=1,
        codes=["NOT_FOUND"],
        source="coordinator",
        recorded_at=repo.clock.now(),
    )
    closed = service.transition(
        case, event(5, "coordinator"), "RESOLVED", outcome=outcome, related=related
    )
    assert closed.closed_at and closed.outcomes == ["NOT_FOUND"]
    repo.clock.sleep(seconds)
    if seconds == 21600:
        with pytest.raises(ConditionFailed):
            service.transition(closed, event(6, "coordinator"), "DISPATCHING")
        return
    reopened = service.transition(closed, event(6, "coordinator"), "DISPATCHING")
    assert reopened.dispatch_epoch == 2 and not reopened.closed_at


@pytest.mark.parametrize("target", ["ASSIGNED", "DISPATCHING"])
def test_queue_rank(service: CaseService, target: str) -> None:
    repo = service.repo
    case = service.create("q", event(1), night=NIGHT)
    row = repo.read("q")
    created = row["createdAt"]
    assert row["queueRank"] == 2 and row["GSI1SK"] == f"2#{created}"
    repo.clock.sleep(60)
    case = service.transition(case, event(2), "DISPATCHING")
    repo.commit(repo.update(case, {"state": case.state, "queueRank": 3, "GSI1SK": f"3#{created}"}))
    case = service.transition(repo.get("q"), event(3), "ESCALATED")
    assert case.queue_rank == 3 and repo.read("q")["GSI1SK"] == f"0#{created}"
    related = (repo.put("companion", target),) if target == "ASSIGNED" else ()
    service.transition(case, event(4, "coordinator"), target, volunteer_id="v1", related=related)
    assert repo.read("q")["GSI1SK"] == f"3#{created}"


def test_versioned_triage(service: CaseService) -> None:
    from garmahat.contracts import InputRefs, Inputs
    from garmahat.services.triage import TriageRequest, TriageService

    repo = service.repo
    service.create("cold", event(1), night=NIGHT)
    inputs = Inputs(apparent_temperature_c=6, weather_observed_at=repo.clock.now())
    refs = InputRefs(report_ids=["r1"])
    triage = TriageService({})
    request = TriageRequest("cold", 1, "एक आदमी बेहोश है", "hi", "devanagari", inputs, refs)
    with ThreadPoolExecutor(2) as pool:
        results = [pool.submit(triage.run, repo, request) for _ in range(2)]
    first = results[0].result()
    assert first == results[1].result() == triage.run(repo, request)
    assert first.engine == "stub" and "चिकित्सा" in first.output.summary_local
    row = repo.read("cold")
    assert row["summaryEn"] == first.output.summary_en and row["urgencyLevel"] == "CRITICAL"
    assert row["triageVersion"] == 1 and row["eventSeq"] == row["version"] == 2
    triage.run(repo, TriageRequest("cold", 2, "one man", "en", "latin", inputs, refs, "new_report"))
    assert repo.read("cold")["eventSeq"] == 3
    assert triage.run(repo, request) == first
