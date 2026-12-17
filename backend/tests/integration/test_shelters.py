from datetime import timedelta, timezone

import pytest

from garmahat.contracts import BedUpdate
from garmahat.services.case import stamp
from garmahat.services.shelters import BedResult, ShelterService
from tests.integration.conftest import World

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
