"""PLAN §12.2 races on DynamoDB Local: N threads released by a barrier hit the same items."""

from collections import Counter
from datetime import timedelta
from functools import partial
from itertools import count

import pytest

from garmahat.adapters.dynamo import ConditionFailed, encode
from garmahat.contracts import EventEnvelope
from garmahat.domain.entities import Case
from garmahat.services.case import CaseService, stamp
from garmahat.services.offers import ClaimConflict, ClaimOutcome, ClaimResult, WithdrawReason
from tests.integration.conftest import VOLUNTEER, World, run_parallel

pytestmark = pytest.mark.ddb
W, L = ClaimOutcome.WON, ClaimOutcome.LOST_RACE
_ids = count(1)


def redeliver(w: World, offer_id: str, key: str, now=None) -> ClaimResult:
    """What the queue does when a handler gives up on a conflict: deliver it again."""
    vid = offer_id.split(".")[3]
    for _ in range(5):
        try:
            return w.svc.claim(offer_id, vid, key, VOLUNTEER, now)
        except ClaimConflict:
            continue
    raise AssertionError("claim kept conflicting")


def assert_one_winner(w: World, case: str, vids: list[str], offers: list[str], results: list):
    assert all(isinstance(r, ClaimResult) for r in results), results
    winners = [r for r in results if r.outcome is W]
    assert len(winners) == 1
    win = winners[0]
    states = Counter(w.state(o) for o in offers)
    assert states["ACCEPTED"] == 1 and states["ACCEPTED"] + states["LOST_RACE"] + states[
        "WITHDRAWN"
    ] == len(offers)
    assert len(w.rows(case, "ASSIGN#")) == 1 and len(w.rows(case, "EVT#")) == 1
    c = w.get(f"CASE#{case}")
    assert (c["state"], c["assignedVolunteerId"], c["eventSeq"], c["version"]) == (
        "ASSIGNED", win.volunteer_id, 2, 2,
    )  # fmt: skip
    for vid in vids:
        v = w.volunteer_item(vid)
        assert v["activeCount"] == (1 if vid == win.volunteer_id else 0) <= v["maxActive"]
    # One notification decision per loser: the winner's sweep Notice or their own reply, never both.
    swept = [n.volunteer_id for n in win.withdrawn]
    assert len(swept) == len(set(swept))
    for r in results:
        if r is win:
            continue
        assert r.outcome in (L, ClaimOutcome.OFFER_WITHDRAWN), r
        assert int(r.notify) + swept.count(r.volunteer_id) == 1, r
        if r.outcome is L:
            assert r.winner_first_name == "Asha"


def test_race1_quick(world: World) -> None:
    run_race1(world, 3, 5)


@pytest.mark.race
@pytest.mark.parametrize("n, iterations", [(2, 150), (3, 125), (10, 125), (50, 100)])
def test_race1_one_winner(world: World, n: int, iterations: int) -> None:
    run_race1(world, n, iterations)


def run_race1(w: World, n: int, iterations: int) -> None:
    for _ in range(iterations):
        case = w.case()
        vids = [w.volunteer("Asha Test") for _ in range(n)]
        offers = [w.offer(case, v) for v in vids]
        channel = ("wa", "web")
        calls = [partial(redeliver, w, o, f"{channel[j % 2]}:{o}") for j, o in enumerate(offers)]
        results = run_parallel(calls)
        assert_one_winner(w, case, vids, offers, results)


@pytest.mark.race
def test_race2_one_volunteer_two_cases(world: World) -> None:
    for _ in range(50):
        vid = world.volunteer()
        cases = [world.case(), world.case()]
        offers = [world.offer(c, vid) for c in cases]
        results = run_parallel([partial(redeliver, world, o, "k") for o in offers])
        assert Counter(r.outcome for r in results)[W] == 1
        loser = next(r for r in results if r.outcome is not W)
        assert loser.outcome in (ClaimOutcome.AT_CAPACITY, ClaimOutcome.OFFER_WITHDRAWN)
        assert sorted(world.state(o) for o in offers) == ["ACCEPTED", "WITHDRAWN"]
        v = world.volunteer_item(vid)
        assert v["activeCount"] == 1 <= v["maxActive"]
        loser = next(c for c, o in zip(cases, offers, strict=True) if world.state(o) != "ACCEPTED")
        c = world.get(f"CASE#{loser}")
        assert (c["state"], c["eventSeq"], world.rows(loser, "ASSIGN#")) == ("DISPATCHING", 1, [])


@pytest.mark.race
@pytest.mark.parametrize("side", [-0.05, 0.05])
def test_race3_accept_at_expiry(world: World, side: float) -> None:
    seen = Counter()
    for _ in range(40):
        case, vid = world.case(), world.volunteer()
        offer = world.offer(case, vid, ttl=30)
        deadline = world.clock.now() + timedelta(seconds=30)
        accept_at = deadline + timedelta(seconds=side)
        expire_at = deadline + timedelta(seconds=0.05)
        results = run_parallel(
            [
                partial(redeliver, world, offer, "k", accept_at),
                partial(world.svc.expire_round, case, 1, 1, expire_at),
            ]
        )
        assert not any(isinstance(r, Exception) for r in results), results
        claim_result, state = results[0], world.state(offer)
        c, v = world.get(f"CASE#{case}"), world.volunteer_item(vid)
        seen[state] += 1
        if state == "ACCEPTED":
            assert side < 0 and claim_result.outcome is W
            assert (c["state"], v["activeCount"], len(world.rows(case, "ASSIGN#"))) == (
                "ASSIGNED", 1, 1,
            )  # fmt: skip
        else:
            assert state == "EXPIRED" and claim_result.outcome is ClaimOutcome.OFFER_EXPIRED
            assert (c["state"], c["eventSeq"], v["activeCount"]) == ("DISPATCHING", 1, 0)
            assert world.rows(case, "ASSIGN#") == []
    assert side < 0 or seen["ACCEPTED"] == 0


def event(actor: str = "coordinator") -> EventEnvelope:
    n = next(_ids)
    return EventEnvelope(
        spec_version="1.0", event_id=f"{n:026}", type="case.state_changed",
        occurred_at="2026-12-17T00:00:00Z", source="test", mode="real", city_id="patna",
        correlation={}, idempotency_key=str(n), actor={"type": actor, "ref": "c1"}, payload={},
    )  # fmt: skip


CLOSE_INDEX = {"cancel": 2, "merge": 5}  # The case update's position in transition()'s writes


def close_case(w: World, cases: CaseService, closer: str, case: str, snap):
    if closer == "withdraw":
        return w.svc.withdraw_case_offers(case, WithdrawReason.CASE_CLOSED)
    target = "CANCELLED" if closer == "cancel" else "MERGED"
    survivor = cases.repo.get(w.case())
    return cases.transition(snap, event(), target, reason="COORDINATOR_CLOSED", survivor=survivor)


@pytest.mark.race
@pytest.mark.parametrize("closer", ["cancel", "merge", "withdraw"])
def test_race4_accept_vs_case_closing(world: World, closer: str) -> None:
    cases = CaseService(world.svc.repo)
    for _ in range(30):
        case, vid = world.case(), world.volunteer()
        offer = world.offer(case, vid)
        snap = cases.repo.get(case)
        close = partial(close_case, world, cases, closer, case, snap)
        claim_result, closing = run_parallel([partial(redeliver, world, offer, "k"), close])
        assert isinstance(claim_result, ClaimResult)
        c, v = world.get(f"CASE#{case}"), world.volunteer_item(vid)
        assigned, closed = "activeAssignment" in c, c["state"] in ("CANCELLED", "MERGED")
        assert not (assigned and closed)  # Never both assigned and closed.
        if claim_result.outcome is W:
            assert assigned and v["activeCount"] == 1 and world.state(offer) == "ACCEPTED"
            if closer == "withdraw":
                assert closing == ()  # Nothing was pending any more
            else:  # The close lost on its version guard: that exact condition, not any error.
                assert isinstance(closing, ConditionFailed), closing
                assert closing.args[0] == CLOSE_INDEX[closer]
        else:
            assert not assigned and v["activeCount"] == 0 and world.state(offer) == "WITHDRAWN"
            assert world.rows(case, "ASSIGN#") == []
            if closer == "withdraw":
                assert claim_result.outcome is ClaimOutcome.OFFER_WITHDRAWN
                assert [n.offer_id for n in closing] == [offer] != [] and not claim_result.notify
            else:
                assert claim_result.outcome is ClaimOutcome.CASE_CLOSED and closed
                assert claim_result.cancellation_reasons[1] == "ConditionalCheckFailed"
                assert not isinstance(closing, Exception), closing


def test_forced_close_between_read_and_write(world: World) -> None:
    """The exact orderings a random race may miss, using the hook seam."""
    cases = CaseService(world.svc.repo)
    case, vid = world.case(), world.volunteer()
    offer = world.offer(case, vid)
    snap = cases.repo.get(case)
    # Cancel commits after the claim's read and before its write: the claim loses on item 2.
    world.svc.hook = lambda point, oid: cases.transition(
        snap, event(), "CANCELLED", reason="COORDINATOR_CLOSED"
    )
    lost = world.svc.claim(offer, vid, "k", VOLUNTEER)
    assert lost.outcome is ClaimOutcome.CASE_CLOSED
    assert lost.cancellation_reasons[:3] == ("None", "ConditionalCheckFailed", "None")
    # The reverse: the claim commits after the cancel's snapshot, so the cancel's guard fails.
    case2, vid2 = world.case(), world.volunteer()
    offer2 = world.offer(case2, vid2)
    snap2 = cases.repo.get(case2)
    world.svc.hook = None
    assert world.svc.claim(offer2, vid2, "k", VOLUNTEER).outcome is W
    with pytest.raises(ConditionFailed) as failed:
        cases.transition(snap2, event(), "CANCELLED", reason="COORDINATOR_CLOSED")
    assert failed.value.args[0] == CLOSE_INDEX["cancel"]
    assert world.get(f"CASE#{case2}")["state"] == "ASSIGNED"


@pytest.mark.race
def test_race4_accept_vs_release(world: World) -> None:
    cases = CaseService(world.svc.repo)
    for _ in range(30):
        holder = world.volunteer("Asha Test", activeCount=1)
        rival = world.volunteer("Bina Test")
        case = world.case("ASSIGNED", activeAssignment=1, assignedVolunteerId=holder)
        world.put(PK=f"CASE#{case}", SK="ASSIGN#1", volunteerId=holder, claimedAt="2026-12-17")
        world.client.update_item(
            TableName=world.table,
            Key=encode({"PK": f"VOL#{holder}", "SK": "META"}),
            UpdateExpression="SET activeCaseId = :c",
            ExpressionAttributeValues=encode({":c": case}),
        )
        offer = world.offer(case, rival)  # Sent before the holder won; its tap is late
        snap = cases.repo.get(case)
        release = partial(release_case, world, cases, snap, holder)
        claim_result, released = run_parallel([partial(redeliver, world, offer, "k"), release])
        assert isinstance(released, Case) and released.state == "DISPATCHING", released
        assert claim_result.outcome in (L, ClaimOutcome.CASE_CLOSED), claim_result
        assert claim_result.cancellation_reasons[1] == "ConditionalCheckFailed"  # case item
        c = world.get(f"CASE#{case}")
        assert (c["state"], c["dispatchEpoch"], "activeAssignment" in c) == (
            "DISPATCHING",
            2,
            False,
        )
        assert world.volunteer_item(rival)["activeCount"] == 0
        assert world.volunteer_item(holder)["activeCount"] == 0
        assigns = world.rows(case, "ASSIGN#")
        assert len(assigns) == 1 and "releasedAt" in assigns[0]
        assert world.state(offer) in ("LOST_RACE", "WITHDRAWN")


def release_case(w: World, cases: CaseService, snap: Case, holder: str):
    """PLAN §7.3 Release: case back to DISPATCHING in a new epoch, assignment and volunteer freed."""
    now = stamp(w.clock.now())
    related = (
        {
            "Update": {
                "TableName": w.table,
                "Key": encode({"PK": f"CASE#{snap.case_id}", "SK": "ASSIGN#1"}),
                "UpdateExpression": "SET releasedAt = :now, releaseReason = :r",
                "ConditionExpression": "attribute_not_exists(releasedAt)",
                "ExpressionAttributeValues": encode({":now": now, ":r": "VOLUNTEER_RELEASED"}),
            }
        },
        {
            "Update": {
                "TableName": w.table,
                "Key": encode({"PK": f"VOL#{holder}", "SK": "META"}),
                "UpdateExpression": "SET activeCount = activeCount - :one REMOVE activeCaseId",
                "ConditionExpression": "activeCaseId = :c AND activeCount > :zero",
                "ExpressionAttributeValues": encode({":one": 1, ":zero": 0, ":c": snap.case_id}),
            }
        },
    )
    ev = event("volunteer")
    ev = ev.model_copy(update={"actor": ev.actor.model_copy(update={"ref": holder})})
    return cases.transition(snap, ev, "DISPATCHING", related=related)


@pytest.mark.race
def test_race7_same_accept_twice(world: World) -> None:
    for i in range(30):
        case, vid = world.case(), world.volunteer()
        offer = world.offer(case, vid)
        clock = world.clock.now()
        if i % 2:  # Sequential redelivery.
            results = [redeliver(world, offer, "tap") for _ in range(2)]
        else:  # Both deliveries in flight at once, a few microseconds apart.
            calls = [
                partial(redeliver, world, offer, "tap", clock + timedelta(microseconds=d))
                for d in (0, 7)
            ]
            results = run_parallel(calls)
        assert sorted(r.outcome for r in results) == [ClaimOutcome.ALREADY_WON, W]
        c = world.get(f"CASE#{case}")
        assert (c["eventSeq"], c["version"], world.volunteer_item(vid)["activeCount"]) == (2, 2, 1)
        assert len(world.rows(case, "ASSIGN#")) == len(world.rows(case, "EVT#")) == 1
