import logging
from collections.abc import Iterator
from unittest.mock import Mock

import pytest
from botocore.client import BaseClient
from conftest import World, make_table

from garmahat.adapters.dynamo import CaseRepository
from garmahat.contracts import InputRefs, Inputs
from garmahat.jobs import rescore
from garmahat.services import workflow
from garmahat.services.case import stamp
from garmahat.services.offers import OfferService, offer_key
from garmahat.services.triage import TriageRequest, TriageService
from garmahat.testing.clock import FakeClock

pytestmark = pytest.mark.ddb


@pytest.fixture
def local(ddb: BaseClient, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[World, Mock, Mock]]:
    table = make_table(ddb, ("GSI1", "GSI4"))
    repo = CaseRepository(ddb, table, FakeClock())
    signal, cloudwatch = Mock(), Mock()
    monkeypatch.setattr(workflow, "repository", lambda: repo)
    monkeypatch.setattr(workflow, "signal", signal)
    client = Mock(return_value=cloudwatch)
    monkeypatch.setattr(rescore.boto3, "client", client)
    world = World(OfferService(repo))
    at = stamp(repo.clock.now())
    world.put(PK="CITY#patna", SK="WX#cool", apparentC=12, observedAt=at)
    world.put(PK="CITY#patna", SK="WX#warm", apparentC=17, observedAt=at)
    try:
        yield world, signal, cloudwatch
    finally:
        ddb.delete_table(TableName=table)


def triage(world: World, cid: str, text: str, version: int = 1) -> int:
    req = TriageRequest(
        cid,
        version,
        text,
        "en",
        "latin",
        Inputs(apparent_temperature_c=12, weather_observed_at=world.clock.now()),
        InputRefs(report_ids=[]),
    )
    return TriageService({}).run(world.svc.repo, req).score_breakdown.score


def test_wait_raises_level_and_same_level_only_updates_rank_and_score(local) -> None:
    world, signal, metrics = local
    repo = world.svc.repo
    rising = world.case(state="NEW")
    steady = world.case(state="NEEDS_INFO")
    assert triage(world, rising, "one elderly man") == 44
    assert triage(world, rising, "one elderly man wet on pavement", version=2) == 53
    assert triage(world, steady, "one elderly man") == 44
    before = {cid: repo.read(cid) for cid in (rising, steady)}
    world.clock.advance(600)

    rescore.handler({}, None)

    raised, same = (repo.read(cid) for cid in (rising, steady))
    assert (raised["urgencyLevel"], raised["urgencyScore"]) == ("HIGH", 55)
    assert raised["eventSeq"] == before[rising]["eventSeq"] + 1
    assert raised["version"] == before[rising]["version"] + 1
    assert raised["GSI1SK"] == f"2#{raised['createdAt']}"
    [event] = world.rows(rising, "EVT#")
    assert (event["action"], event["fromLevel"], event["toLevel"]) == (
        "case.rescored",
        "MEDIUM",
        "HIGH",
    )
    assert same == before[steady] | {
        "urgencyScore": 46,
        "GSI1SK": f"3#{same['createdAt']}",
        "version": before[steady]["version"] + 1,
    }
    assert not world.rows(steady, "EVT#")
    signal.assert_called_once_with(rising, repo=repo)
    metrics.put_metric_data.assert_not_called()

    rescore.handler({}, None)
    assert [repo.read(cid) for cid in (rising, steady)] == [raised, same]
    assert world.rows(rising, "EVT#") == [event]
    signal.assert_called_once()


def test_ineligible_cases_and_level_floor(local) -> None:
    world, signal, _ = local
    repo = world.svc.repo
    cases = [
        world.case(state="ASSIGNED", activeAssignment=1),
        world.case(state="RESOLVED"),
        world.case(mode="drill"),
        world.case(activeAssignment=1),
        world.case(),
    ]
    for cid in cases[:-1]:
        triage(world, cid, "one elderly man wet on pavement")
    before = [repo.read(cid) for cid in cases]
    critical = world.case(state="ESCALATED")
    triage(world, critical, "one man unresponsive")
    never_lower = world.case()
    triage(world, never_lower, "one elderly man")
    repo.commit(repo.update(repo.get(never_lower), {"urgencyLevel": "HIGH"}))
    world.clock.advance(600)

    rescore.handler({}, None)

    assert [repo.read(cid) for cid in cases] == before
    assert repo.read(critical)["urgencyLevel"] == "CRITICAL"
    assert repo.read(critical)["GSI1SK"] == f"0#{before[0]['createdAt']}"
    assert repo.read(never_lower)["urgencyLevel"] == "HIGH"
    assert repo.read(never_lower)["urgencyScore"] == 46
    signal.assert_not_called()


def test_coordinator_override_yields_only_to_red_flag(local) -> None:
    world, signal, _ = local
    repo = world.svc.repo
    cid = world.case()
    assert triage(world, cid, "one elderly man wet on pavement") == 53
    row = repo.read(cid, "TRIAGE#1")
    row["record"]["score_breakdown"]["level_reason"] = "coordinator_override"
    world.put(**row)
    world.clock.advance(600)
    rescore.handler({}, None)
    assert repo.read(cid)["urgencyLevel"] == "MEDIUM"
    assert repo.read(cid)["urgencyScore"] == 55
    signal.assert_not_called()

    repo.commit(repo.update(repo.get(cid), {"redFlags": ["unresponsive"]}))
    rescore.handler({}, None)
    assert repo.read(cid)["urgencyLevel"] == "CRITICAL"
    signal.assert_called_once_with(cid, repo=repo)


def test_version_race_skips_case_until_next_run(local, monkeypatch: pytest.MonkeyPatch) -> None:
    world, signal, _ = local
    repo = world.svc.repo
    cid = world.case()
    triage(world, cid, "one elderly man wet on pavement")
    world.clock.advance(600)
    commit = repo.commit

    def race(*writes: dict) -> None:
        monkeypatch.setattr(repo, "commit", commit)
        commit(repo.update(repo.get(cid), {"concurrentChange": True}))
        commit(*writes)

    monkeypatch.setattr(repo, "commit", race)
    rescore.handler({}, None)
    assert repo.read(cid)["urgencyScore"] == 53
    assert not world.rows(cid, "EVT#")
    signal.assert_not_called()

    rescore.handler({}, None)
    assert repo.read(cid)["urgencyScore"] == 55
    assert repo.read(cid)["concurrentChange"] is True
    assert len(world.rows(cid, "EVT#")) == 1
    signal.assert_called_once_with(cid, repo=repo)


def test_stale_offers_use_t11_and_emit_metric_once(local, caplog: pytest.LogCaptureFixture) -> None:
    world, signal, metrics = local
    case = world.case(state="CANCELLED")
    stale, boundary, recent = (world.offer(case, f"test-{ttl}", ttl=ttl) for ttl in (39, 40, 70))
    world.clock.advance(100)
    with caplog.at_level(logging.INFO):
        rescore.handler({}, None)
        rescore.handler({}, None)

    retired = world.get(*offer_key(stale))
    assert retired["state"] == "EXPIRED"
    assert "GSI4PK" not in retired and "GSI4SK" not in retired
    assert world.state(boundary) == world.state(recent) == "PENDING"
    assert f"offer.expired offerId={stale}" in caplog.text
    assert f"offer.expired_late offerId={stale} latenessMs=61000" in caplog.text
    metrics.put_metric_data.assert_called_once_with(
        Namespace="Garmahat",
        MetricData=[
            {"MetricName": "OfferExpiryLatenessMs", "Value": 61000, "Unit": "Milliseconds"}
        ],
    )
    signal.assert_not_called()
