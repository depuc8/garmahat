"""PLAN §7.2 claim table (one test per row), §7.3 pass, expire and withdraw."""

import logging
from datetime import timedelta
from hashlib import sha256

import pytest

from garmahat.services.offers import (
    ClaimConflict,
    ClaimInvariantError,
    ClaimOutcome,
    OfferNotFound,
    WithdrawReason,
    parse_offer_id,
    request_token,
)
from tests.integration.conftest import VOLUNTEER, World

pytestmark = pytest.mark.ddb
NOW = None  # claims use the service clock


def claim(w: World, offer_id: str, key: str = "k1", **kw):
    vid = parse_offer_id(offer_id)[3]
    return w.svc.claim(offer_id, vid, key, VOLUNTEER, **kw)


def test_won_writes_all_five_items(world: World) -> None:
    w = world
    case, vid = w.case(), w.volunteer()
    other = w.volunteer("Bina Test")
    mine = w.offer(case, vid)
    theirs = w.offer(case, other)
    result = claim(w, mine)
    assert result.outcome is ClaimOutcome.WON and result.eta_s == 300 and result.attempts == 1
    assert [(n.volunteer_id, n.outcome) for n in result.withdrawn] == [(other, "WITHDRAWN")]
    assert (w.state(mine), w.state(theirs)) == ("ACCEPTED", "WITHDRAWN")
    offer = w.get(f"CASE#{case}", f"OFFER#1#1#{vid}")
    assert "GSI4PK" not in offer and "respondedAt" in offer
    c = w.get(f"CASE#{case}")
    assert (c["state"], c["activeAssignment"], c["assignedVolunteerId"]) == ("ASSIGNED", 1, vid)
    assert (c["version"], c["eventSeq"], c["GSI1SK"].startswith("2#")) == (2, 2, True)
    v = w.volunteer_item(vid)
    assert (v["activeCount"], v["activeCaseId"], v["tonightCount"]) == (1, case, 1)
    assign = w.get(f"CASE#{case}", "ASSIGN#1")
    assert (assign["volunteerId"], assign["etaS"], assign["offerRank"]) == (vid, 300, 1)
    events = w.rows(case, "EVT#")
    assert [(e["action"], e["fromState"], e["toState"]) for e in events] == [
        ("CLAIMED", "DISPATCHING", "ASSIGNED")
    ]


def test_won_from_escalated(world: World) -> None:
    case, vid = world.case("ESCALATED"), world.volunteer()
    assert claim(world, world.offer(case, vid)).outcome is ClaimOutcome.WON


def test_duplicate_after_commit_is_a_no_op(world: World) -> None:
    case, vid = world.case(), world.volunteer()
    offer = world.offer(case, vid)
    assert claim(world, offer).outcome is ClaimOutcome.WON
    again = claim(world, offer)
    assert again.outcome is ClaimOutcome.ALREADY_WON
    c = world.get(f"CASE#{case}")
    assert (c["eventSeq"], world.volunteer_item(vid)["activeCount"]) == (2, 1)


def set_state(w: World, case: str, vid: str, state: str) -> None:
    w.client.update_item(
        TableName=w.table,
        Key={"PK": {"S": f"CASE#{case}"}, "SK": {"S": f"OFFER#1#1#{vid}"}},
        UpdateExpression="SET #s = :a",
        ExpressionAttributeNames={"#s": "state"},
        ExpressionAttributeValues={":a": {"S": state}},
    )


def test_row1_accepted_between_read_and_write_is_already_won(world: World, caplog) -> None:
    case, vid = world.case(), world.volunteer()
    offer = world.offer(case, vid)
    # Forced interleaving: the read sees PENDING, then another tap commits before our write.
    world.svc.hook = lambda point, oid: set_state(world, case, vid, "ACCEPTED")
    with caplog.at_level(logging.INFO, "garmahat.offers"):
        result = claim(world, offer)
    assert result.outcome is ClaimOutcome.ALREADY_WON
    assert result.cancellation_reasons[0] == "ConditionalCheckFailed"
    assert "claim.duplicate" in caplog.text
    assert world.get(f"CASE#{case}")["state"] == "DISPATCHING"


LATE = {
    "EXPIRED": ClaimOutcome.OFFER_EXPIRED,
    "WITHDRAWN": ClaimOutcome.OFFER_WITHDRAWN,
    "PASSED": ClaimOutcome.OFFER_WITHDRAWN,
    "LOST_RACE": ClaimOutcome.LOST_RACE,
}


@pytest.mark.parametrize("state", LATE)
def test_row2_late_accept_on_closed_offer(world: World, state: str, caplog) -> None:
    case, vid = world.case(), world.volunteer()
    offer = world.offer(case, vid, state=state)
    with caplog.at_level(logging.INFO, "garmahat.offers"):
        result = claim(world, offer)
    assert result.outcome is LATE[state] and world.state(offer) == state
    assert "claim.late" in caplog.text
    assert world.get(f"CASE#{case}")["state"] == "DISPATCHING"


def test_row3_pending_but_past_expiry_becomes_expired(world: World) -> None:
    case, vid = world.case(), world.volunteer()
    offer = world.offer(case, vid, ttl=-1)
    assert claim(world, offer).outcome is ClaimOutcome.OFFER_EXPIRED
    assert world.state(offer) == "EXPIRED"
    assert "GSI4PK" not in world.get(f"CASE#{case}", f"OFFER#1#1#{vid}")


def test_row4_lost_race_names_the_winner(world: World, caplog) -> None:
    case = world.case()
    winner, loser = world.volunteer("Asha Test"), world.volunteer("Bina Test")
    won, lost = world.offer(case, winner), world.offer(case, loser)
    assert claim(world, won).outcome is ClaimOutcome.WON
    world.client.update_item(  # Undo the sweep so the loser's own tap decides it.
        TableName=world.table, Key={"PK": {"S": f"CASE#{case}"}, "SK": {"S": f"OFFER#1#1#{loser}"}},
        UpdateExpression="SET #s = :p", ExpressionAttributeNames={"#s": "state"},
        ExpressionAttributeValues={":p": {"S": "PENDING"}},
    )  # fmt: skip
    with caplog.at_level(logging.INFO, "garmahat.offers"):
        result = claim(world, lost)
    assert result.outcome is ClaimOutcome.LOST_RACE and result.winner_first_name == "Asha"
    assert result.notify and world.state(lost) == "LOST_RACE"
    assert "claim.lost_race" in caplog.text and "item2=ConditionalCheckFailed" in caplog.text
    assert "Asha" not in caplog.text  # IDs only


@pytest.mark.parametrize(
    "case_state, case_epoch", [("CANCELLED", 1), ("MERGED", 1), ("RESOLVED", 1), ("DISPATCHING", 2)]
)
def test_row5_case_gone(world: World, case_state: str, case_epoch: int) -> None:
    case, vid = world.case(case_state, epoch=case_epoch), world.volunteer()
    offer = world.offer(case, vid)
    result = claim(world, offer)
    assert result.outcome is ClaimOutcome.CASE_CLOSED and world.state(offer) == "WITHDRAWN"
    assert world.volunteer_item(vid)["activeCount"] == 0


def test_row6_busy_names_the_held_case(world: World) -> None:
    held = world.case("ASSIGNED", activeAssignment=1, shortRef="GM-0099")
    vid = world.volunteer(activeCount=1, activeCaseId=held)
    case = world.case()
    offer = world.offer(case, vid)
    result = claim(world, offer)
    assert result.outcome is ClaimOutcome.AT_CAPACITY and result.busy_short_ref == "GM-0099"
    assert world.state(offer) == "WITHDRAWN"
    c = world.get(f"CASE#{case}")  # The transaction is atomic: nothing else changed.
    assert (c["state"], c["eventSeq"], "activeAssignment" in c) == ("DISPATCHING", 1, False)
    assert world.rows(case, "ASSIGN#") == []


def test_row7_off_duty(world: World) -> None:
    case, vid = world.case(), world.volunteer(onDuty=False)
    offer = world.offer(case, vid)
    result = claim(world, offer)
    assert result.outcome is ClaimOutcome.NOT_ON_DUTY and world.state(offer) == "WITHDRAWN"
    assert world.get(f"CASE#{case}")["state"] == "DISPATCHING"


def test_row8_transaction_conflict_retries_then_succeeds(world: World, caplog) -> None:
    case, vid = world.case(), world.volunteer()
    offer = world.offer(case, vid)
    real, calls, tokens = world.client.transact_write_items, [], []

    def flaky(**kwargs):
        tokens.append(kwargs["ClientRequestToken"])
        calls.append(1)
        if len(calls) <= 2:
            raise world.client.exceptions.TransactionCanceledException(
                {"Error": {"Code": "TransactionCanceledException", "Message": "conflict"},
                 "CancellationReasons": [{"Code": "TransactionConflict"}] * 5},
                "TransactWriteItems",
            )  # fmt: skip
        return real(**kwargs)

    world.client.transact_write_items = flaky
    try:
        before = world.clock.now()
        with caplog.at_level(logging.INFO, "garmahat.offers"):
            result = claim(world, offer)
    finally:
        del world.client.transact_write_items
    assert result.outcome is ClaimOutcome.WON and result.attempts == 3
    assert caplog.text.count("claim.conflict_retry") == 2
    assert world.clock.now() > before  # Backoff went through the clock, not time.sleep.
    assert len(set(tokens)) == 1  # Every retry reuses the idempotency token.


def test_conflict_exhausted_raises_and_writes_nothing(world: World) -> None:
    case, vid = world.case(), world.volunteer()
    offer = world.offer(case, vid)

    def always(**kwargs):
        raise world.client.exceptions.TransactionCanceledException(
            {"Error": {"Code": "TransactionCanceledException", "Message": "c"},
             "CancellationReasons": [{"Code": "TransactionConflict"}] * 5},
            "TransactWriteItems",
        )  # fmt: skip

    world.client.transact_write_items = always
    try:
        with pytest.raises(ClaimConflict):
            claim(world, offer)
    finally:
        del world.client.transact_write_items
    assert world.state(offer) == "PENDING"


def test_request_token_is_sha256_prefix() -> None:
    assert request_token("C.1.1.V", "k") == sha256(b"C.1.1.Vk").hexdigest()[:36]
    assert len(request_token("C.1.1.V", "k")) == 36


def test_claim_rejects_bad_input(world: World) -> None:
    case, vid = world.case(), world.volunteer()
    offer = world.offer(case, vid)
    with pytest.raises(ValueError, match="another volunteer"):
        world.svc.claim(offer, "someone-else", "k", VOLUNTEER)
    with pytest.raises(OfferNotFound):
        claim(world, f"{case}.1.9.{vid}")


def test_win_withdraws_the_winners_other_offers_through_gsi4(world: World) -> None:
    vid, case_a, case_b = world.volunteer(), world.case(), world.case()
    a, b = world.offer(case_a, vid), world.offer(case_b, vid)
    result = claim(world, a)
    assert world.state(b) == "WITHDRAWN"
    assert [(n.volunteer_id, n.offer_id, n.reason) for n in result.withdrawn] == [
        (vid, b, "VOLUNTEER_BUSY")
    ]


def test_pass_writes_offer_and_bumps_event_seq(world: World, caplog) -> None:
    case, vid = world.case(), world.volunteer()
    offer = world.offer(case, vid)
    with caplog.at_level(logging.INFO, "garmahat.offers"):
        result = world.svc.pass_offer(offer, vid, "too_far")
    assert result.passed and world.state(offer) == "PASSED"
    row = world.get(f"CASE#{case}", f"OFFER#1#1#{vid}")
    assert row["passReason"] == "too_far" and "GSI4PK" not in row
    c = world.get(f"CASE#{case}")
    assert (c["eventSeq"], c["version"], c["state"]) == (2, 1, "DISPATCHING")
    assert "offer.passed" in caplog.text
    again = world.svc.pass_offer(offer, vid, "too_far")
    assert (again.passed, again.offer_state) == (False, "PASSED")
    assert world.get(f"CASE#{case}")["eventSeq"] == 2  # The failed pass wrote nothing.
    with pytest.raises(ValueError, match="reason"):
        world.svc.pass_offer(offer, vid, "tired")


def test_pass_after_accept_changes_nothing(world: World) -> None:
    case, vid = world.case(), world.volunteer()
    offer = world.offer(case, vid)
    claim(world, offer)
    result = world.svc.pass_offer(offer, vid, "busy")
    assert (result.passed, result.offer_state) == (False, "ACCEPTED")


def test_expire_round_only_expires_due_pending_offers(world: World, caplog) -> None:
    case = world.case()
    v1, v2, v3, v4 = (world.volunteer() for _ in range(4))
    due = world.offer(case, v1, ttl=30)
    also = world.offer(case, v2, ttl=30)
    later = world.offer(case, v3, ttl=300)
    accepted = world.offer(case, v4, state="ACCEPTED", ttl=30)
    elsewhere = world.offer(case, v1, ttl=30, round_no=2)
    now = world.clock.now() + timedelta(seconds=31)
    with caplog.at_level(logging.INFO, "garmahat.offers"):
        result = world.svc.expire_round(case, 1, 1, now)
    assert {n.offer_id for n in result.expired} == {due, also}
    assert result.not_due == (later,)
    states = [world.state(o) for o in (due, also, later, accepted, elsewhere)]
    assert states == ["EXPIRED", "EXPIRED", "PENDING", "ACCEPTED", "PENDING"]
    assert caplog.text.count("offer.expired") == 2
    assert world.svc.expire_round(case, 1, 1, now).expired == ()  # Idempotent.
    assert "GSI4PK" not in world.get(f"CASE#{case}", f"OFFER#1#1#{v1}")


def test_withdraw_only_applies_to_pending(world: World, caplog) -> None:
    case, vid, other = world.case(), world.volunteer(), world.volunteer()
    pending, accepted = world.offer(case, vid), world.offer(case, other, state="ACCEPTED")
    with caplog.at_level(logging.INFO, "garmahat.offers"):
        assert world.svc.withdraw(pending, "CASE_CLOSED") is True
    assert world.svc.withdraw(pending, "CASE_CLOSED") is False
    assert world.svc.withdraw(accepted, "CASE_CLOSED") is False
    assert (world.state(pending), world.state(accepted)) == ("WITHDRAWN", "ACCEPTED")
    row = world.get(f"CASE#{case}", f"OFFER#1#1#{vid}")
    assert row["withdrawReason"] == "CASE_CLOSED" and "GSI4PK" not in row
    assert caplog.text.count("offer.withdrawn") == 1
    assert world.get(f"CASE#{case}")["eventSeq"] == 1  # Withdraw does not write the case.


def conflict_once(world: World, times: int):
    """Make the first `times` transactions fail with TransactionConflict, then pass through."""
    real, calls = world.client.transact_write_items, []

    def flaky(**kwargs):
        calls.append(kwargs)
        if len(calls) <= times:
            raise world.client.exceptions.TransactionCanceledException(
                {
                    "Error": {"Code": "TransactionCanceledException", "Message": "c"},
                    "CancellationReasons": [{"Code": "TransactionConflict"}] * 5,
                },
                "TransactWriteItems",
            )
        return real(**kwargs)

    world.client.transact_write_items = flaky
    return calls


def test_retry_that_crosses_the_deadline_loses(world: World) -> None:
    case, vid = world.case(), world.volunteer()
    offer = world.offer(case, vid, ttl=0.03)  # The backoff (>= 40 ms) outlasts the offer.
    calls = conflict_once(world, 1)
    try:
        result = claim(world, offer)
    finally:
        del world.client.transact_write_items
    assert len(calls) == 2 and result.attempts == 2
    assert result.outcome is ClaimOutcome.OFFER_EXPIRED and world.state(offer) == "EXPIRED"
    assert world.get(f"CASE#{case}")["state"] == "DISPATCHING"
    first, second = (c["TransactItems"][0]["Update"] for c in calls)
    assert (
        first["ExpressionAttributeValues"][":now"]["S"]
        < second["ExpressionAttributeValues"][":now"]["S"]
    )


def test_failed_sweep_is_finished_when_the_winner_taps_again(world: World) -> None:
    case, vid, other = world.case(), world.volunteer(), world.volunteer("Bina Test")
    mine, theirs = world.offer(case, vid), world.offer(case, other)
    real = world.svc.withdraw_case_offers

    def broken(*args, **kwargs):
        raise RuntimeError("sweep crashed")

    world.svc.withdraw_case_offers = broken
    try:
        with pytest.raises(RuntimeError):
            claim(world, mine)
    finally:
        world.svc.withdraw_case_offers = real
    assert (world.state(mine), world.state(theirs)) == ("ACCEPTED", "PENDING")
    again = claim(world, mine)  # The redelivery
    assert again.outcome is ClaimOutcome.ALREADY_WON
    assert [n.offer_id for n in again.withdrawn] == [theirs] and world.state(theirs) == "WITHDRAWN"
    assert claim(world, mine).withdrawn == ()  # Idempotent: nothing left to retire
    assert world.get(f"CASE#{case}")["eventSeq"] == 2


def test_sweep_never_touches_newer_epoch_or_newer_offers(world: World) -> None:
    case, vid, other = world.case(), world.volunteer(), world.volunteer("Bina Test")
    mine = world.offer(case, vid)
    old = world.offer(case, other)
    newer_epoch = world.offer(case, other, epoch=2)
    claim(world, mine)
    world.clock.advance(5)
    later_case = world.case()
    later = world.offer(later_case, vid)  # Sent after the claim
    again = claim(world, mine)  # A delayed sweep running again
    assert again.withdrawn == ()
    assert (world.state(old), world.state(newer_epoch), world.state(later)) == (
        "WITHDRAWN",
        "PENDING",
        "PENDING",
    )


def test_automatic_offer_must_match_the_case_round(world: World) -> None:
    case, vid = world.case(round=2), world.volunteer()
    stale = world.offer(case, vid, round_no=1)
    result = claim(world, stale)
    assert result.outcome is ClaimOutcome.OFFER_EXPIRED and world.state(stale) == "EXPIRED"
    assert "activeAssignment" not in world.get(f"CASE#{case}")
    manual = world.offer(case, vid, round_no=0)  # Manual assignments are round 0: exempt
    assert claim(world, manual, key="k2").outcome is ClaimOutcome.WON


def test_city_is_bound_from_the_case(world: World) -> None:
    case, vid = world.case(), world.volunteer(cityId="gaya")
    with pytest.raises(ClaimInvariantError, match="another city"):
        claim(world, world.offer(case, vid))
    assert world.get(f"CASE#{case}")["state"] == "DISPATCHING"


def test_each_loser_gets_exactly_one_notification_decision(world: World) -> None:
    case = world.case()
    a, b, c = world.volunteer(), world.volunteer(), world.volunteer()
    won, swept, expired = world.offer(case, a), world.offer(case, b), world.offer(case, c)
    result = claim(world, won)
    assert [n.offer_id for n in result.withdrawn] == [swept, expired]
    # The sweep owns their notices, so their own late taps stay silent, however often they tap.
    assert [claim(world, swept, key=f"t{i}").notify for i in range(2)] == [False, False]
    assert claim(world, swept).outcome is ClaimOutcome.OFFER_WITHDRAWN
    # An offer the timer expired has no notice owner yet: the first late tap gets the reply.
    d = world.volunteer()
    stale = world.offer(world.case(), d, ttl=-1, state="EXPIRED")
    assert [claim(world, stale, key=f"t{i}").notify for i in range(2)] == [True, False]


def test_withdraw_reason_is_an_allowlisted_code(world: World, caplog) -> None:
    case, vid = world.case(), world.volunteer()
    offer = world.offer(case, vid)
    with pytest.raises(ValueError):
        world.svc.withdraw(offer, "Asha said she is tired")
    assert world.state(offer) == "PENDING"
    with caplog.at_level(logging.INFO, "garmahat.offers"):
        assert world.svc.withdraw(offer, WithdrawReason.OFF_DUTY)
    assert "reason=OFF_DUTY" in caplog.text
