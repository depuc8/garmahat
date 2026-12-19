"""Dashboard assignment competes with volunteer acceptance on DynamoDB Local."""

from datetime import timedelta
from functools import partial
from threading import Barrier
from typing import Any
from unittest.mock import Mock

import pytest

from garmahat.handlers import volunteer
from garmahat.services import intake, messenger
from garmahat.services.case import stamp
from garmahat.services.conversations import Conversations, minutes
from garmahat.services.offers import AssignmentError, ClaimOutcome
from tests.integration.conftest import VOLUNTEER, World, run_parallel

pytestmark = pytest.mark.ddb


def assign(service: Conversations, cid: str, vid: str, group: str = "coordinator") -> dict:
    return volunteer.resolve(
        service,
        {
            "info": {"fieldName": "assignCase"},
            "arguments": {"caseId": cid, "volunteerId": vid, "reason": "  near shelter   "},
            "identity": {"username": "operator", "sub": "actor-id", "groups": [group]},
            "requestId": "invocation",
        },
    )


@pytest.mark.parametrize(
    ("state", "group"), [("DISPATCHING", "coordinator"), ("ESCALATED", "admin")]
)
def test_assign_and_notify(
    world: World, monkeypatch: pytest.MonkeyPatch, state: str, group: str
) -> None:
    cid = world.case(state, location={"point": {"lat": 25, "lng": 85}})
    world.put(PK=f"CASE#{cid}", SK="REPORTER#reporter", channel="sim")
    vid = world.volunteer(lastPos={"lat": 25, "lng": 86}, travelMode="car")
    other = world.volunteer()
    offers = [world.offer(cid, v) for v in (vid, other)]
    offers.append(world.offer(world.case(), vid))
    service = Conversations(world.svc.repo, Mock())
    signal, contact = Mock(), Mock()
    monkeypatch.setattr(service, "_signal", signal)
    monkeypatch.setattr(messenger, "contact", contact)

    assert assign(service, cid, vid, group) == {"caseId": cid}
    meta = world.svc.repo.read(cid)
    assert (meta["state"], meta["activeAssignment"], meta["assignedVolunteerId"]) == (
        "ASSIGNED",
        1,
        vid,
    )
    [manual] = world.rows(cid, "OFFER#1#0#")
    assert (manual["kind"], manual["state"], manual["round"]) == ("manual", "ACCEPTED", 0)
    assert manual["sentAt"] == manual["respondedAt"] == stamp(world.clock.now())
    assert manual["expiresAt"] == stamp(world.clock.now() + timedelta(seconds=60))
    assert "GSI4PK" not in manual
    assert all(world.state(o) == "WITHDRAWN" for o in offers)
    [event] = world.rows(cid, "EVT#")
    assert event["action"] == "assigned manually by coordinator"
    assert event["reason"] == "near shelter" and event["fromState"] == state
    [assignment] = world.rows(cid, "ASSIGN#")
    for row in (manual, assignment, event):
        assert (row["actor"], row["actorId"]) == ("coordinator", "actor-id")
    assert world.volunteer_item(vid)["activeCount"] == 1
    assert world.volunteer_item(other)["activeCount"] == 0
    signal.assert_called_once_with(cid, manual["offerId"] + ":won")
    sent = [(c.args[1]["id"], c.args[3], c.args[5]) for c in contact.call_args_list]
    assert [(pid, key) for pid, key, _ in sent] == [
        (vid, "volunteer.assignment"),
        ("reporter", "reporter.claim_eta"),
        (other, "volunteer.lost_race"),
        (vid, "volunteer.withdrawn"),
    ]
    assert "destination=25.0,85.0" in sent[0][2]["place"]
    assert assignment["etaS"] == manual["ranking"]["travelTimeS"] > 0
    assert sent[1][2]["minutes"] == minutes(assignment["etaS"])
    assert "near shelter" not in str(sent)


def test_redelivery_and_reason_limit(world: World) -> None:
    cid, vid = world.case(), world.volunteer()
    call = partial(world.svc.assign_manual, cid, vid, "  " + "x" * 205, "actor")
    assert call("first").outcome == ClaimOutcome.WON
    assert call("first").outcome == ClaimOutcome.ALREADY_WON
    with pytest.raises(AssignmentError, match="Case already assigned"):
        call("second")
    [event] = world.rows(cid, "EVT#")
    assert event["reason"] == "x" * 200
    assert world.volunteer_item(vid)["activeCount"] == 1


@pytest.mark.parametrize(
    "unavailable", [{"onDuty": False}, {"activeCount": 1}, {"cityId": "elsewhere"}]
)
def test_refusals_leave_no_writes(world: World, unavailable: dict[str, Any]) -> None:
    service = Conversations(world.svc.repo, Mock())
    vid, cid = world.volunteer(**unavailable), world.case()
    assigned = world.case("ASSIGNED", activeAssignment=1, assignedVolunteerId=world.volunteer())
    world.offer(cid, world.volunteer())

    def snapshot() -> list:
        return [
            world.volunteer_item(vid),
            *world.svc.repo.query("CASE#" + assigned, ""),
            *world.svc.repo.query("CASE#" + cid, ""),
        ]

    before = snapshot()
    for group in ("volunteer", "staff"):
        with pytest.raises(PermissionError):
            assign(service, cid, vid, group)
    assert assign(service, cid, vid) == {"error": "Volunteer not available"}
    assert assign(service, assigned, vid) == {"error": "Case already assigned"}
    assert assign(service, "unknown", vid) == {"error": "Not found"}
    assert assign(service, cid, "unknown") == {"error": "Not found"}
    assert snapshot() == before


@pytest.mark.race
def test_race1_manual_vs_volunteer(world: World) -> None:
    for _ in range(200):
        cid, chosen, tapping = world.case(), world.volunteer(), world.volunteer()
        oid = world.offer(cid, tapping)
        # Both attempts read an open case before either can commit.
        gate = Barrier(2, timeout=5)

        def synchronize(point: str, offer_id: str, gate: Barrier = gate) -> None:
            if point == "claim.read":
                gate.wait()
                world.svc.hook = None

        world.svc.hook = synchronize
        manual, tap = run_parallel(
            [
                partial(world.svc.assign_manual, cid, chosen, "nearby", "actor", "dashboard"),
                partial(world.svc.claim, oid, tapping, "tap", VOLUNTEER),
            ]
        )
        if isinstance(manual, AssignmentError):
            assert str(manual) == "Case already assigned"
            assert tap.outcome == ClaimOutcome.WON
            winner = tapping
        else:
            assert manual.outcome == ClaimOutcome.WON
            assert tap.outcome == ClaimOutcome.LOST_RACE
            winner = chosen
        offers = world.rows(cid, "OFFER#")
        assert [o["volunteerId"] for o in offers if o["state"] == "ACCEPTED"] == [winner]
        assert len(world.rows(cid, "ASSIGN#")) == len(world.rows(cid, "EVT#")) == 1
        meta = world.svc.repo.read(cid)
        assert (meta["assignedVolunteerId"], meta["eventSeq"], meta["version"]) == (winner, 2, 2)
        for vid in (chosen, tapping):
            vol = world.volunteer_item(vid)
            assert vol["activeCount"] == vol.get("tonightCount", 0) == int(vid == winner)


@pytest.mark.parametrize(
    ("ttl", "expected"),
    [
        (600, ClaimOutcome.LOST_RACE),
        (0, ClaimOutcome.OFFER_EXPIRED),
        (-1, ClaimOutcome.OFFER_EXPIRED),
    ],
)
def test_sweep_finishes_during_accept(world: World, ttl: int, expected: ClaimOutcome) -> None:
    cid, chosen, tapping = world.case(), world.volunteer(), world.volunteer()
    oid = world.offer(cid, tapping, ttl=ttl)

    def win_before_write(point: str, offer_id: str) -> None:
        assert (point, offer_id) == ("claim.read", oid)
        world.svc.hook = None
        result = world.svc.assign_manual(cid, chosen, "nearby", "actor", "dashboard")
        assert [notice.offer_id for notice in result.withdrawn] == [oid]

    world.svc.hook = win_before_write
    tap = world.svc.claim(oid, tapping, "tap", VOLUNTEER)
    assert tap.outcome == expected and not tap.notify
    assert world.state(oid) == "WITHDRAWN"
    assert world.svc.claim(oid, tapping, "later", VOLUNTEER).outcome == ClaimOutcome.OFFER_WITHDRAWN


def test_duty_changes_between_read_and_write(world: World) -> None:
    cid, vid = world.case(), world.volunteer()
    before = world.svc.repo.read(cid)

    def end_shift(point: str, offer_id: str) -> None:
        assert point == "claim.read"
        world.put(**dict(world.volunteer_item(vid), onDuty=False))

    world.svc.hook = end_shift
    with pytest.raises(AssignmentError, match="Volunteer not available"):
        world.svc.assign_manual(cid, vid, "nearby", "actor", "dashboard")
    assert list(world.svc.repo.query(f"CASE#{cid}", "")) == [before]
    assert world.volunteer_item(vid)["activeCount"] == 0


def test_replay_after_release_cannot_claim_new_epoch(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    cid, vid = world.case(), world.volunteer()
    call = partial(world.svc.assign_manual, cid, vid, "nearby", "actor", "request")
    assert call().outcome == ClaimOutcome.WON
    monkeypatch.setattr(intake, "start_epoch", Mock())
    Conversations(world.svc.repo, Mock()).assignment(vid, cid, "RELEASE", epoch=1)
    released = world.svc.repo.read(cid)
    assert released["dispatchEpoch"] == 2 and "activeAssignment" not in released
    with pytest.raises(AssignmentError, match="Case already assigned"):
        call()
    assert world.svc.repo.read(cid) == released
    assert world.volunteer_item(vid)["activeCount"] == 0
    assert not world.rows(cid, "OFFER#2#") and not world.rows(cid, "ASSIGN#2")


def test_manual_winners_automatic_tap_is_silent(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    cid, vid = world.case(), world.volunteer()
    oid = world.offer(cid, vid)
    service = Conversations(world.svc.repo, Mock())
    contact = Mock()
    monkeypatch.setattr(messenger, "contact", contact)
    replies = []

    def tap_before_withdrawal(point: str, offer_id: str) -> None:
        if point == "withdraw.read" and offer_id == oid:
            replies.append(service.respond(vid, oid, True, "tap"))

    world.svc.hook = tap_before_withdrawal
    assert (
        world.svc.assign_manual(cid, vid, "nearby", "actor", "request").outcome == ClaimOutcome.WON
    )
    assert [reply["outcome"] for reply in replies] == ["ALREADY_WON"]
    contact.assert_not_called()
