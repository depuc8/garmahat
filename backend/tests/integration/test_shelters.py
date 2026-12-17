from datetime import timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from botocore.client import BaseClient

from garmahat.adapters.dynamo import CaseRepository
from garmahat.config import Configuration
from garmahat.contracts import BedUpdate
from garmahat.services.case import stamp
from garmahat.services.offers import ClaimOutcome, OfferService
from garmahat.services.shelters import BedResult, ShelterService
from garmahat.testing.clock import FakeClock
from tests.integration.conftest import VOLUNTEER, World, make_table

pytestmark = pytest.mark.ddb


def test_absolute_beds(world: World) -> None:
    repo = world.svc.repo
    service = ShelterService(repo)
    pk = "SHELTER#s"
    world.put(PK=pk, SK="META", capacity=5, caretakerId="caretaker")
    now = world.clock.now()
    earlier = (now - timedelta(minutes=1)).astimezone(timezone(timedelta(hours=5, minutes=30)))
    assert service.record_beds("s", 5, now, "voice") == BedResult("recorded", 5)
    for at in [earlier, now]:
        assert service.record_beds("s", 1, at, "text").status == "stale"
    world.clock.advance(10)
    for n in [-1, 6, 2001]:
        result = service.record_beds("s", n, world.clock.now(), "text")
        assert result == BedResult("capacity", 5)
    row = world.get(pk)
    assert (row["freeBeds"], row["bedsSource"], row["bedsUpdatedAt"]) == (5, "voice", stamp(now))
    [audit] = repo.query(pk, "BED#")
    assert audit.pop("SK") == "BED#" + stamp(now)
    audit.pop("PK")
    report = BedUpdate.model_validate(audit)
    assert report.message_time == now and report.actor.id == "caretaker" and report.value == 5
    assert service.record_beds("s", 0, world.clock.now(), "text").status == "recorded"
    assert world.get(pk)["freeBeds"] == 0


def test_claim_survives_recommendation_failure(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    cid, vid = world.case(), world.volunteer()
    offer = world.offer(cid, vid)
    with patch("garmahat.services.offers.assignment_fields", side_effect=ValueError("private")):
        assert world.svc.claim(offer, vid, "tap", VOLUNTEER).outcome == ClaimOutcome.WON
    assignment = world.get("CASE#" + cid, "ASSIGN#1")
    assert assignment["volunteerId"] == vid
    assert "recommendedShelterId" not in assignment and "recommendationReason" not in assignment
    assert caplog.messages == [f"Shelter recommendation skipped for caseId={cid}"]
    assert "private" not in caplog.text


def test_claim_selects_from_city_once(ddb: BaseClient) -> None:
    table = make_table(ddb, ("GSI2", "GSI4"))
    try:
        repo = CaseRepository(ddb, table, FakeClock())
        w = World(OfferService(repo))
        config = Configuration.from_file(
            Path(__file__).resolve().parents[3] / "tools/seed/data/patna-config.json"
        )
        w.put(PK="CITY#patna", SK="META", configVersion=1)
        w.put(PK="CITY#patna", SK="CONFIG#1", **config.config.model_dump(by_alias=True))
        point = {"lat": 25, "lng": 85}
        cid = w.case(location={"point": point}, triageVersion=1)
        person = {"age_group": "adult", "sex": "male", "conditions": []}
        output = {"people_count": 1, "people": [person]}
        w.put(PK="CASE#" + cid, SK="TRIAGE#1", record={"output": output})
        for kind in ["WOMEN", "MEN"]:
            w.put(
                PK="SHELTER#" + kind,
                SK="META",
                cityId="patna",
                id=kind,
                type=kind,
                active=True,
                location=point,
                freeBeds=2,
                bedsUpdatedAt=stamp(w.clock.now()),
                GSI2PK="SHELTER#patna",
                GSI2SK="zone#" + kind,
            )
        vid = w.volunteer()
        args = (w.offer(cid, vid), vid, "tap", VOLUNTEER)
        assert w.svc.claim(*args).outcome == ClaimOutcome.WON
        assignment = repo.read(cid, "ASSIGN#1")
        assert assignment["recommendedShelterId"] == "MEN" and assignment["recommendationReason"]
        w.clock.advance(5 * 3600)
        assert w.svc.claim(*args).outcome == ClaimOutcome.ALREADY_WON
        assert repo.read(cid, "ASSIGN#1") == assignment
    finally:
        ddb.delete_table(TableName=table)
