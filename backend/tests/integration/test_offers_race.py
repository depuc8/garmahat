"""PLAN §12.2 races on DynamoDB Local: N threads released by a barrier hit the same items."""

from collections import Counter
from datetime import timedelta
from functools import partial
from itertools import count

import pytest

from garmahat.contracts import EventEnvelope
from garmahat.services.case import CaseService
from garmahat.services.offers import ClaimConflict, ClaimOutcome, ClaimResult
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
    # Every loser is told exactly once: by the winner's sweep or by their own LOST_RACE reply.
    swept = {n.volunteer_id for n in win.withdrawn}
    for r in results:
        if r is win:
            continue
        assert r.outcome in (L, ClaimOutcome.LATE), r
        told_by_self = r.outcome is L and r.notify
        assert told_by_self != (r.volunteer_id in swept), r
        if r.outcome is L:
            assert r.winner_first_name == "Asha"


def test_race1_quick(world: World) -> None:
    run_race1(world, 3, 5)


@pytest.mark.race
@pytest.mark.parametrize("n, iterations", [(2, 200), (3, 150), (10, 150)])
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
            assert state == "EXPIRED" and claim_result.outcome is ClaimOutcome.LATE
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


def close_case(w: World, cases: CaseService, closer: str, case: str, snap):
    if closer == "withdraw":
        return w.svc.withdraw_case_offers(case, "CASE_CANCELLED")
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
        results = run_parallel([partial(redeliver, world, offer, "k"), close])
        claim_result, closing = results
        assert isinstance(claim_result, ClaimResult)
        c, v = world.get(f"CASE#{case}"), world.volunteer_item(vid)
        assigned = "activeAssignment" in c
        closed = c["state"] in ("CANCELLED", "MERGED")
        assert not (assigned and closed)  # Never both assigned and closed.
        assert world.state(offer) in ("ACCEPTED", "WITHDRAWN")
        if claim_result.outcome is W:
            assert assigned and v["activeCount"] == 1 and world.state(offer) == "ACCEPTED"
            if closer != "withdraw":
                assert isinstance(closing, Exception)  # The close lost its version guard.
        else:
            assert not assigned and v["activeCount"] == 0 and world.state(offer) == "WITHDRAWN"
            assert claim_result.outcome in (ClaimOutcome.CASE_GONE, ClaimOutcome.LATE)
            assert world.rows(case, "ASSIGN#") == []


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
        assert sorted(r.outcome for r in results) == [ClaimOutcome.DUPLICATE, W]
        c = world.get(f"CASE#{case}")
        assert (c["eventSeq"], c["version"], world.volunteer_item(vid)["activeCount"]) == (2, 2, 1)
        assert len(world.rows(case, "ASSIGN#")) == len(world.rows(case, "EVT#")) == 1
