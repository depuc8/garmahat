"""Claim, pass, expire and withdraw: the offer transactions of PLAN §7.2 and §7.3.

Every function is idempotent and every state change is a conditional write or one transaction.
Nothing here sends a message: results list who must be told, and the messenger lane does it.
Logs carry IDs only, never phone numbers, names or message text.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from hashlib import sha256
from random import uniform
from typing import Any, Literal

from boto3.dynamodb.types import TypeDeserializer
from ulid import ULID

from garmahat.adapters.dynamo import CaseRepository, encode
from garmahat.contracts.claim import Actor
from garmahat.domain.offer_transitions import can_transition
from garmahat.services.case import stamp
from garmahat.services.dispatch import manual_offer
from garmahat.services.shelters import assignment_fields

log = logging.getLogger("garmahat.offers")

MAX_CONFLICT_RETRIES = 3
PASS_REASONS = ("too_far", "no_stock", "busy", "other")
Hook = Callable[[str, str], None]


class ClaimOutcome(StrEnum):
    """The names of contracts/claim.schema.json `result.outcome`, exactly."""

    WON = "WON"
    ALREADY_WON = "ALREADY_WON"
    LOST_RACE = "LOST_RACE"
    OFFER_EXPIRED = "OFFER_EXPIRED"
    OFFER_WITHDRAWN = "OFFER_WITHDRAWN"
    CASE_CLOSED = "CASE_CLOSED"
    AT_CAPACITY = "AT_CAPACITY"
    NOT_ON_DUTY = "NOT_ON_DUTY"


class WithdrawReason(StrEnum):
    """Allowlisted `withdrawReason` codes. Free text never reaches the table or the logs."""

    CASE_TAKEN = "CASE_TAKEN"  # Another volunteer won the case.
    VOLUNTEER_BUSY = "VOLUNTEER_BUSY"  # The volunteer just took a case.
    CASE_CLOSED = "CASE_CLOSED"  # Cancelled, merged, resolved or re-dispatched.
    OFF_DUTY = "OFF_DUTY"
    AT_CAPACITY = "AT_CAPACITY"


class AssignmentError(ValueError):
    """A safe, user-facing refusal of a dashboard assignment."""


@dataclass(frozen=True)
class _Manual:
    case: dict
    offer: dict
    reason: str


class OfferNotFound(LookupError):
    """The offer item does not exist."""


class ClaimConflict(RuntimeError):
    """The transaction still conflicted after the retries. Nothing was written; retry later."""


class ClaimInvariantError(RuntimeError):
    """A claim failed in a way the §7.2 table does not describe (bad data, not a race)."""


@dataclass(frozen=True)
class Notice:
    """One volunteer to tell about an offer this call retired. The caller sends the message."""

    volunteer_id: str
    offer_id: str
    outcome: Literal["WITHDRAWN", "EXPIRED"]
    reason: str


@dataclass(frozen=True)
class ClaimResult:
    outcome: ClaimOutcome
    offer_id: str
    case_id: str
    volunteer_id: str
    short_ref: str | None = None
    winner_first_name: str | None = None  # LOST_RACE
    busy_short_ref: str | None = None  # AT_CAPACITY: the case the volunteer already holds
    dispatch_epoch: int | None = None
    eta_s: int | None = None  # WON
    # WON and ALREADY_WON: the other offers this call retired, volunteers to thank.
    withdrawn: tuple[Notice, ...] = ()
    # The one notification decision for this volunteer. False when a retirer's Notice (or an
    # earlier reply) already owns the message, so a loser is told exactly once.
    notify: bool = True
    attempts: int = 1
    cancellation_reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class PassResult:
    passed: bool
    offer_state: str  # the state the offer is in now


@dataclass(frozen=True)
class ExpireResult:
    expired: tuple[Notice, ...]
    not_due: tuple[str, ...]  # still PENDING with expiresAt in the future


@dataclass(frozen=True)
class _Reasons:
    codes: tuple[str, ...]
    items: tuple[dict[str, Any], ...]


def parse_offer_id(offer_id: str) -> tuple[str, int, int, str]:
    """`<caseId>.<epoch>.<round>.<volunteerId>` → (caseId, epoch, round, volunteerId)."""
    try:
        case_id, epoch, round_no, volunteer_id = offer_id.split(".", 3)
        return case_id, int(epoch), int(round_no), volunteer_id
    except ValueError as exc:
        raise ValueError(f"malformed offer id {offer_id!r}") from exc


def offer_key(offer_id: str) -> tuple[str, str]:
    case_id, epoch, round_no, volunteer_id = parse_offer_id(offer_id)
    return f"CASE#{case_id}", f"OFFER#{epoch}#{round_no}#{volunteer_id}"


def request_token(offer_id: str, idempotency_key: str) -> str:
    return sha256((offer_id + idempotency_key).encode()).hexdigest()[:36]


def _plain(item: dict | None) -> dict[str, Any]:
    return {k: TypeDeserializer().deserialize(v) for k, v in (item or {}).items()}


def _eta(offer: dict[str, Any]) -> int:
    ranking = offer.get("ranking") or {}
    return int(ranking.get("travelTimeS", ranking.get("travel_time_s", 0)))


def _log(event: str, **ids: object) -> None:
    log.info("%s %s", event, " ".join(f"{k}={v}" for k, v in ids.items() if v is not None))


class OfferService:
    """`hook(point, offer_id)` runs between each read and the write that follows it (tests only)."""

    def __init__(self, repo: CaseRepository, hook: Hook | None = None) -> None:
        self.repo, self.hook = repo, hook
        self.client, self.table, self.clock = repo.client, repo.table, repo.clock

    # -- helpers ------------------------------------------------------------------------

    def _seam(self, point: str, offer_id: str) -> None:
        if self.hook:
            self.hook(point, offer_id)

    def _get(self, pk: str, sk: str = "META") -> dict[str, Any]:
        row = self.client.get_item(
            TableName=self.table, Key=encode({"PK": pk, "SK": sk}), ConsistentRead=True
        )
        return _plain(row.get("Item"))

    def _query(self, pk: str, prefix: str) -> list[dict[str, Any]]:
        args: dict[str, Any] = {
            "TableName": self.table,
            "KeyConditionExpression": "PK = :pk AND begins_with(SK, :sk)",
            "ExpressionAttributeValues": encode({":pk": pk, ":sk": prefix}),
            "ConsistentRead": True,
        }
        return self._pages(args)

    def _pages(self, args: dict[str, Any]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        while True:
            page = self.client.query(**args)
            rows.extend(_plain(item) for item in page.get("Items", []))
            if "LastEvaluatedKey" not in page:
                return rows
            args["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def _update_offer(
        self, pk: str, sk: str, sets: dict[str, Any], condition: str, extra: dict | None = None
    ) -> bool:
        """Conditional offer write that also leaves the pending index. False if it did not apply."""
        values = {
            ":new": sets.pop("state"),
            ":pending": "PENDING",
            **sets_values(sets),
            **(extra or {}),
        }
        expression = "SET #state = :new" + "".join(f", {k} = :{k}" for k in sets)
        expression += " REMOVE GSI4PK, GSI4SK"
        try:
            self.client.update_item(
                TableName=self.table,
                Key=encode({"PK": pk, "SK": sk}),
                UpdateExpression=expression,
                ConditionExpression=condition,
                ExpressionAttributeNames={"#state": "state"},
                ExpressionAttributeValues=encode(values),
            )
        except self.client.exceptions.ConditionalCheckFailedException:
            return False
        return True

    # -- claim (§7.2) -------------------------------------------------------------------

    def assign_manual(
        self, case_id: str, volunteer_id: str, reason: str, coordinator_id: str, request: str
    ) -> ClaimResult:
        case = self.repo.read(case_id)
        if case.get("mode") != "real":
            raise AssignmentError("Not found")
        epoch = case["dispatchEpoch"]
        oid = f"{case_id}.{epoch}.0.{volunteer_id}"
        actor = Actor(type="coordinator", id=coordinator_id)
        # A release advances the epoch, but the original request still belongs to the
        # old offer. Look across all rounds and epochs before creating a new one.
        for saved in self.repo.query(case["PK"], "OFFER#"):
            if saved.get("idempotencyKey") == request and saved.get("actorId") == coordinator_id:
                self._check_manual_replay(saved, oid)
                return self.claim(oid, volunteer_id, request, actor)
        if "activeAssignment" in case or case["state"] in ("ASSIGNED", "ON_SITE"):
            raise AssignmentError("Case already assigned")
        if case["state"] not in ("DISPATCHING", "ESCALATED"):
            raise AssignmentError("Case not open for assignment")
        vol = self.repo.read_item(f"VOL#{volunteer_id}")
        if not vol:
            raise AssignmentError("Not found")
        if (
            vol.get("cityId") != case["cityId"]
            or vol.get("onDuty") is not True
            or vol["activeCount"] >= vol["maxActive"]
        ):
            raise AssignmentError("Volunteer not available")
        offer = manual_offer(case, vol, self.clock.now())
        return self.claim(
            oid,
            volunteer_id,
            request,
            actor,
            manual=_Manual(case, offer, reason.strip()[:200].rstrip()),
        )

    def _check_manual_replay(self, saved: dict, oid: str) -> None:
        cid, epoch, _, vid = parse_offer_id(oid)
        case = self.repo.read(cid)
        if (
            saved.get("state") != "ACCEPTED"
            or saved.get("offerId") != oid
            or saved.get("dispatchEpoch") != epoch
            or case.get("dispatchEpoch") != epoch
            or case.get("activeAssignment") != epoch
            or case.get("assignedVolunteerId") != vid
            or case.get("state") != "ASSIGNED"
            or self.repo.read(cid, f"ASSIGN#{epoch}").get("offerId") != oid
        ):
            raise AssignmentError("Case already assigned") from None

    def claim(
        self,
        offer_id: str,
        volunteer_id: str,
        idempotency_key: str,
        actor: Actor,
        now: datetime | None = None,
        *,
        manual: _Manual | None = None,
    ) -> ClaimResult:
        case_id, _, _, offer_volunteer = parse_offer_id(offer_id)
        if volunteer_id != offer_volunteer:
            raise ValueError("offer belongs to another volunteer")
        if not can_transition("PENDING", "ACCEPTED", actor.type):
            raise ValueError(f"{actor.type} cannot accept an offer")
        # A caller-supplied `now` is an offset from the clock, so backoff still moves time on.
        skew = now - self.clock.now() if now else timedelta(0)
        for attempt in range(1, MAX_CONFLICT_RETRIES + 2):
            at = self.clock.now() + skew
            result = self._claim_once(
                offer_id, volunteer_id, idempotency_key, actor, at, attempt, manual
            )
            if result:
                return result
            if attempt > MAX_CONFLICT_RETRIES:
                break
            _log("claim.conflict_retry", offerId=offer_id, caseId=case_id, attempt=attempt)
            self.clock.sleep(uniform(0.02, 0.04) * 2**attempt)
        raise ClaimConflict(offer_id)

    def _claim_once(
        self,
        offer_id: str,
        volunteer_id: str,
        key: str,
        actor: Actor,
        now: datetime,
        attempt: int,
        manual: _Manual | None,
    ) -> ClaimResult | None:
        """One read and one transaction. None means a transaction conflict: retry."""
        case_id, epoch, _, _ = parse_offer_id(offer_id)
        pk, offer_sk = offer_key(offer_id)
        offer = manual.offer if manual else self._get(pk, offer_sk)
        if not offer:
            raise OfferNotFound(offer_id)
        base = {
            "offer_id": offer_id,
            "case_id": case_id,
            "volunteer_id": volunteer_id,
            "short_ref": offer.get("shortRef"),
            "dispatch_epoch": epoch,
            "attempts": attempt,
        }
        if offer.get("state") == "ACCEPTED":  # A duplicate tap needs no transaction.
            return self._already_won(base, offer.get("respondedAt"))
        case = manual.case if manual else self._get(pk)
        self._seam("claim.read", offer_id)

        at = stamp(now)
        if manual and offer["expiresAt"] <= at:
            raise AssignmentError("Manual offer expired")
        rank_key = f"{case.get('queueRank', 2)}#{case.get('createdAt', at)}"
        eta = _eta(offer)
        writes = self._claim_writes(
            offer, case, offer_id, volunteer_id, key, actor, at, rank_key, manual
        )

        try:
            self.client.transact_write_items(
                TransactItems=writes, ClientRequestToken=request_token(offer_id, key)
            )
        except self.client.exceptions.TransactionCanceledException as exc:
            cancelled = exc.response.get("CancellationReasons", [])
            reasons = _Reasons(
                tuple(r.get("Code", "") for r in cancelled),
                tuple(_plain(r.get("Item")) for r in cancelled),
            )
            if "TransactionConflict" in reasons.codes:
                return None
            if manual:
                return self._manual_loss(reasons, base, actor, key)
            return self._lost(reasons, base, now, offer.get("state") == "PENDING")
        except self.client.exceptions.TransactionInProgressException:
            return None
        except self.client.exceptions.IdempotentParameterMismatchException:
            # The same offer and key already committed with another timestamp: a duplicate tap.
            done = self._get(pk, offer_sk)
            if done.get("state") == "ACCEPTED":
                if manual:
                    self._check_manual_replay(done, offer_id)
                return self._already_won(base, done.get("respondedAt"))
            return None
        _log("claim.won", offerId=offer_id, caseId=case_id, volunteerId=volunteer_id, epoch=epoch)
        notices = self._withdraw_after_win(offer_id, volunteer_id, at)
        return ClaimResult(ClaimOutcome.WON, **base, eta_s=eta, withdrawn=notices)

    def _manual_loss(self, reasons: _Reasons, base: dict, actor: Actor, key: str) -> ClaimResult:
        # No pending item exists to retire on a failed manual claim.
        if len(reasons.codes) < 3:
            raise ClaimInvariantError("Missing cancellation reasons") from None
        if reasons.codes[0] == "ConditionalCheckFailed":
            old = reasons.items[0]
            if old.get("idempotencyKey") == key and old.get("actorId") == actor.id:
                self._check_manual_replay(old, base["offer_id"])
                return self._already_won(base, old["respondedAt"])
            raise AssignmentError("Case already assigned") from None
        if reasons.codes[1] == "ConditionalCheckFailed":
            if not reasons.items[1]:
                raise AssignmentError("Not found") from None
            if "activeAssignment" in reasons.items[1]:
                raise AssignmentError("Case already assigned") from None
            raise AssignmentError("Case not open for assignment") from None
        if reasons.codes[2] == "ConditionalCheckFailed":
            message = "Volunteer not available" if reasons.items[2] else "Not found"
            raise AssignmentError(message) from None
        raise ClaimInvariantError("Unexpected manual assignment cancellation") from None

    def _already_won(self, base: dict, claimed_at: str | None) -> ClaimResult:
        """A repeat of a winning claim. Finish the post-win sweep: it may have failed last time."""
        offer_id, case_id, volunteer_id = base["offer_id"], base["case_id"], base["volunteer_id"]
        _log("claim.duplicate", offerId=offer_id, caseId=case_id, volunteerId=volunteer_id)
        at = claimed_at or stamp(self.clock.now())
        notices = self._withdraw_after_win(offer_id, volunteer_id, at)
        return ClaimResult(ClaimOutcome.ALREADY_WON, **base, withdrawn=notices)

    def _shelter_fields(self, case_id: str, case: dict, at: str) -> dict[str, str]:
        try:
            return assignment_fields(self.repo, case, datetime.fromisoformat(at))
        except Exception:  # noqa: BLE001 - optional recommendations must never block a claim
            log.warning("Shelter recommendation skipped for caseId=%s", case_id)
            return {}

    def _claim_writes(
        self,
        offer: dict,
        case: dict,
        offer_id: str,
        volunteer_id: str,
        key: str,
        actor: Actor,
        at: str,
        rank_key: str,
        manual: _Manual | None,
    ) -> list[dict]:
        case_id, epoch, round_no, _ = parse_offer_id(offer_id)
        pk, offer_sk = offer_key(offer_id)
        # An automatic offer only wins in the round the case is in; manual (round 0) is exempt.
        in_round = " AND #round = :round" if round_no else ""
        # Items 1-3 return the old item on failure so the cancel reason can be mapped.
        ask = {"ReturnValuesOnConditionCheckFailure": "ALL_OLD"}
        if manual:
            # Create and accept atomically. All four other writes share the volunteer path.
            accept = self.repo.put(
                pk,
                offer_sk,
                **dict(offer, state="ACCEPTED"),
                respondedAt=at,
                actor=actor.type,
                actorId=actor.id,
                idempotencyKey=key,
            )
            accept["Put"].update(ask)
        else:
            accept = {
                "Update": {
                    "TableName": self.table,
                    "Key": encode({"PK": pk, "SK": offer_sk}),
                    "UpdateExpression": "SET #state = :accepted, respondedAt = :now"
                    " REMOVE GSI4PK, GSI4SK",
                    "ConditionExpression": "#state = :pending AND expiresAt > :now",
                    "ExpressionAttributeNames": {"#state": "state"},
                    "ExpressionAttributeValues": encode(
                        {":accepted": "ACCEPTED", ":pending": "PENDING", ":now": at}
                    ),
                    **ask,
                }
            }
        assign_case = {
            "Update": {
                "TableName": self.table,
                "Key": encode({"PK": pk, "SK": "META"}),
                "UpdateExpression": "SET #state = :assigned, activeAssignment = :e,"
                " assignedVolunteerId = :v, updatedAt = :now, GSI1SK = :rank"
                " REMOVE unassignedSince ADD version :one, eventSeq :one",
                "ConditionExpression": "#state IN (:dispatching, :escalated)"
                " AND attribute_not_exists(activeAssignment) AND dispatchEpoch = :e" + in_round,
                "ExpressionAttributeNames": {"#state": "state"}
                | ({"#round": "round"} if in_round else {}),
                "ExpressionAttributeValues": encode(
                    {
                        ":assigned": "ASSIGNED",
                        ":dispatching": "DISPATCHING",
                        ":one": 1,
                        ":escalated": "ESCALATED",
                        ":e": epoch,
                        ":v": volunteer_id,
                        ":now": at,
                        ":rank": rank_key,
                    }
                    | ({":round": round_no} if in_round else {})
                ),
                **ask,
            }
        }
        if manual:
            update = assign_case["Update"]
            update["ConditionExpression"] += " AND cityId = :city AND #mode = :real"
            update["ExpressionAttributeNames"]["#mode"] = "mode"
            update["ExpressionAttributeValues"].update(
                encode({":city": case["cityId"], ":real": "real"})
            )
        take_volunteer = {
            "Update": {
                "TableName": self.table,
                "Key": encode({"PK": f"VOL#{volunteer_id}", "SK": "META"}),
                # tonightCount may be absent on a freshly seeded volunteer.
                "UpdateExpression": "SET activeCount = activeCount + :one, activeCaseId = :c,"
                " tonightCount = if_not_exists(tonightCount, :zero) + :one",
                "ConditionExpression": "onDuty = :true AND activeCount < maxActive"
                " AND cityId = :city",
                "ExpressionAttributeValues": encode(
                    {
                        ":one": 1,
                        ":zero": 0,
                        ":c": case_id,
                        ":true": True,
                        ":city": case.get("cityId"),
                    }
                ),
                **ask,
            }
        }
        assignment = {
            "Put": {
                "TableName": self.table,
                "Item": encode(
                    {
                        "PK": pk,
                        "SK": f"ASSIGN#{epoch}",
                        "volunteerId": volunteer_id,
                        "offerId": offer_id,
                        "claimedAt": at,
                        "offerRank": offer.get("rank"),
                        **(
                            {"volunteerName": offer["volunteerName"]}
                            if "volunteerName" in offer
                            else {}
                        ),
                        **self._shelter_fields(case_id, case, at),
                        "etaS": _eta(offer),
                        "actor": actor.type,
                        "actorId": actor.id,
                    }
                ),
                "ConditionExpression": "attribute_not_exists(PK)",
            }
        }
        event = {
            "Put": {
                "TableName": self.table,
                "Item": encode(
                    {
                        "PK": pk,
                        "SK": f"EVT#{at}#{ULID()}",
                        "at": at,
                        "actor": actor.type,
                        "actorId": actor.id,
                        "action": "assigned manually by coordinator" if manual else "CLAIMED",
                        **({"reason": manual.reason} if manual else {}),
                        "fromState": case.get("state"),
                        "toState": "ASSIGNED",
                        "cause": offer_id,
                        "idempotencyKey": key,
                    }
                ),
            }
        }
        return [accept, assign_case, take_volunteer, assignment, event]

    def _owe(self, pk: str, sk: str) -> bool:
        """Claim the one notification for an offer. False if a notice was already assigned."""
        try:
            self.client.update_item(
                TableName=self.table,
                Key=encode({"PK": pk, "SK": sk}),
                UpdateExpression="SET noticed = :t",
                ConditionExpression="attribute_not_exists(noticed)",
                ExpressionAttributeValues=encode({":t": True}),
            )
        except self.client.exceptions.ConditionalCheckFailedException:
            return False
        return True

    def _first_name(self, volunteer_id: str | None) -> str | None:
        words = self._get(f"VOL#{volunteer_id}").get("name", "").split() if volunteer_id else []
        return words[0] if words else None

    def _lost(self, reasons: _Reasons, base: dict, now: datetime, was_pending: bool) -> ClaimResult:
        """Map the failed transaction item to a row of the §7.2 table, in item order."""
        offer_id, case_id, volunteer_id = base["offer_id"], base["case_id"], base["volunteer_id"]
        pk, offer_sk = offer_key(offer_id)
        failed = [i for i, code in enumerate(reasons.codes[:3]) if code == "ConditionalCheckFailed"]
        ids = {"offerId": offer_id, "caseId": case_id, "volunteerId": volunteer_id}
        shown = ",".join(f"item{i + 1}={c}" for i, c in enumerate(reasons.codes))
        base = base | {"cancellation_reasons": reasons.codes}
        if not failed:
            raise ClaimInvariantError(f"{offer_id}: cancelled for {shown}")

        def retire(state: str, **attrs: object) -> bool:
            """Retire the offer if still PENDING; the one notification decision for this tap."""
            sets = {"state": state, "noticed": True, **attrs}
            return self._update_offer(pk, offer_sk, sets, "#state = :pending") or self._owe(
                pk, offer_sk
            )

        index, old = failed[0], reasons.items[failed[0]]
        epoch, round_no = base["dispatch_epoch"], parse_offer_id(offer_id)[2]
        if index == 0:
            if not old:
                raise OfferNotFound(offer_id)
            state = old.get("state")
            if state == "ACCEPTED":
                return self._already_won(base, old.get("respondedAt"))
            _log("claim.late", **ids, offerState=state)
            if state == "PENDING":  # Accepted after expiry, before the timer ran.
                notify = retire("EXPIRED")
            else:
                notify = self._owe(pk, offer_sk)
            if state in ("PENDING", "EXPIRED"):
                return ClaimResult(ClaimOutcome.OFFER_EXPIRED, **base, notify=notify)
            # A winner's sweep can beat an in-flight tap to the pending offer. The sweep
            # owns notification, but that tap still lost the race. Later taps stay late.
            swept = (
                was_pending
                and old.get("withdrawReason") == "CASE_TAKEN"
                and reasons.items[1].get("activeAssignment") == epoch
                and reasons.items[1].get("assignedVolunteerId") != volunteer_id
            )
            if swept and old["expiresAt"] <= stamp(now):
                return ClaimResult(ClaimOutcome.OFFER_EXPIRED, **base, notify=notify)
            if state == "LOST_RACE" or swept:
                winner = self._get(f"CASE#{case_id}").get("assignedVolunteerId")
                name = self._first_name(winner)
                return ClaimResult(
                    ClaimOutcome.LOST_RACE, **base, winner_first_name=name, notify=notify
                )
            return ClaimResult(ClaimOutcome.OFFER_WITHDRAWN, **base, notify=notify)
        if index == 1:
            winner = old.get("assignedVolunteerId")
            taken = "activeAssignment" in old and old.get("dispatchEpoch") == epoch
            if taken and old.get("state") in ("ASSIGNED", "ON_SITE") and winner != volunteer_id:
                notify = retire("LOST_RACE", respondedAt=stamp(now))
                _log("claim.lost_race", **ids, winnerId=winner, reasons=shown)
                return ClaimResult(
                    ClaimOutcome.LOST_RACE,
                    **base,
                    winner_first_name=self._first_name(winner),
                    notify=notify,
                )
            if taken and winner == volunteer_id:  # Won on another offer of this case.
                retire("WITHDRAWN", withdrawReason=WithdrawReason.CASE_TAKEN)
                _log("claim.duplicate", **ids)
                return ClaimResult(ClaimOutcome.ALREADY_WON, **base)
            stale_round = (
                round_no != 0
                and old.get("state") in ("DISPATCHING", "ESCALATED")
                and old.get("dispatchEpoch") == epoch
                and "activeAssignment" not in old
                and old.get("round") != round_no
            )
            if stale_round:  # The offer's round has ended; the timer has not expired it yet.
                _log("claim.late", **ids, offerState="PENDING", reasons=shown)
                return ClaimResult(ClaimOutcome.OFFER_EXPIRED, **base, notify=retire("EXPIRED"))
            notify = retire("WITHDRAWN", withdrawReason=WithdrawReason.CASE_CLOSED)
            _log("claim.case_gone", **ids, caseState=old.get("state"), reasons=shown)
            return ClaimResult(ClaimOutcome.CASE_CLOSED, **base, notify=notify)
        if old and old.get("activeCount", 0) >= old.get("maxActive", 1):
            held = old.get("activeCaseId")
            short_ref = self._get(f"CASE#{held}").get("shortRef") if held else None
            notify = retire("WITHDRAWN", withdrawReason=WithdrawReason.AT_CAPACITY)
            _log("claim.busy", **ids, busyCaseId=held, reasons=shown)
            return ClaimResult(
                ClaimOutcome.AT_CAPACITY, **base, busy_short_ref=short_ref, notify=notify
            )
        if old and old.get("onDuty") is not True:
            notify = retire("WITHDRAWN", withdrawReason=WithdrawReason.OFF_DUTY)
            _log("claim.off_duty", **ids, reasons=shown)
            return ClaimResult(ClaimOutcome.NOT_ON_DUTY, **base, notify=notify)
        # Item 3 failed on the city check, or the volunteer item is missing: bad data.
        raise ClaimInvariantError(f"{offer_id}: volunteer item missing or in another city")

    def _withdraw_after_win(self, won_offer_id: str, volunteer_id: str, claimed_at: str) -> tuple:
        """Retire the case's other pending offers and the winner's other pending offers.

        Idempotent and scoped: only offers of the winning dispatch epoch on this case, and only
        the winner's offers sent no later than the claim, so a late or repeated sweep cannot
        retire a newer round's offers.
        """
        case_id, epoch, _, _ = parse_offer_id(won_offer_id)
        notices = self.withdraw_case_offers(
            case_id, WithdrawReason.CASE_TAKEN, except_offer_id=won_offer_id, epoch=epoch
        )
        mine = self.withdraw_volunteer_offers(
            volunteer_id, WithdrawReason.VOLUNTEER_BUSY, except_case=case_id, sent_by=claimed_at
        )
        return (*notices, *mine)

    # -- withdraw (§7.3) ----------------------------------------------------------------

    def withdraw(
        self,
        offer_id: str,
        reason: WithdrawReason | str,
        *,
        epoch: int | None = None,
        sent_by: str | None = None,
        notice: bool = False,
    ) -> bool:
        """`SET state = WITHDRAWN, withdrawReason IF state = PENDING`. True if it applied.

        `epoch` and `sent_by` (a stamp) narrow the condition for sweeps. `notice` records that
        the caller will tell the volunteer, so a later tap on this offer stays silent.
        """
        reason = WithdrawReason(reason)
        pk, sk = offer_key(offer_id)
        self._seam("withdraw.read", offer_id)
        condition, values = "#state = :pending", {}
        if epoch is not None:
            condition += " AND dispatchEpoch = :ep"
            values[":ep"] = epoch
        if sent_by is not None:
            condition += " AND sentAt <= :sent"
            values[":sent"] = sent_by
        sets: dict[str, Any] = {"state": "WITHDRAWN", "withdrawReason": reason.value}
        if notice:
            sets["noticed"] = True
        ok = self._update_offer(pk, sk, sets, condition, values)
        if ok:
            _log("offer.withdrawn", offerId=offer_id, reason=reason.value)
        return ok

    def _withdraw_all(
        self, offers: list[dict], reason: WithdrawReason, **guards: Any
    ) -> tuple[Notice, ...]:
        notices = []
        for item in offers:
            if item.get("state") != "PENDING":
                continue
            parts = item["SK"].removeprefix("OFFER#").split("#", 2)
            offer_id = ".".join([item["PK"].removeprefix("CASE#"), *parts])
            if self.withdraw(offer_id, reason, notice=True, **guards):
                notices.append(Notice(parts[2], offer_id, "WITHDRAWN", reason.value))
        return tuple(notices)

    def withdraw_case_offers(
        self,
        case_id: str,
        reason: WithdrawReason | str,
        except_offer_id: str | None = None,
        epoch: int | None = None,
    ) -> tuple[Notice, ...]:
        """Withdraw the PENDING offers of a case; one `epoch` only, or all (cancel, merge)."""
        prefix = "OFFER#" if epoch is None else f"OFFER#{epoch}#"
        offers = self._query(f"CASE#{case_id}", prefix)
        keep = offer_key(except_offer_id)[1] if except_offer_id else None
        rows = [o for o in offers if o["SK"] != keep]
        return self._withdraw_all(rows, WithdrawReason(reason), epoch=epoch)

    def withdraw_volunteer_offers(
        self,
        volunteer_id: str,
        reason: WithdrawReason | str,
        except_case: str | None = None,
        sent_by: str | None = None,
    ) -> tuple[Notice, ...]:
        """Withdraw a volunteer's PENDING offers through GSI4 (off duty, or just assigned)."""
        rows = self._pages(
            {
                "TableName": self.table,
                "IndexName": "GSI4",
                "KeyConditionExpression": "GSI4PK = :p",
                "ExpressionAttributeValues": encode({":p": f"VOLPENDING#{volunteer_id}"}),
            }
        )
        rows = [r for r in rows if r["PK"] != f"CASE#{except_case}"]
        return self._withdraw_all(rows, WithdrawReason(reason), sent_by=sent_by)

    # -- pass (§7.3) --------------------------------------------------------------------

    def pass_offer(
        self, offer_id: str, volunteer_id: str, reason: str, now: datetime | None = None
    ) -> PassResult:
        """One transaction: offer → PASSED, and the case item's eventSeq so the decider wakes."""
        case_id, _, _, offer_volunteer = parse_offer_id(offer_id)
        if volunteer_id != offer_volunteer:
            raise ValueError("offer belongs to another volunteer")
        if reason not in PASS_REASONS:
            raise ValueError(f"bad pass reason {reason!r}")
        pk, sk = offer_key(offer_id)
        at = stamp(now or self.clock.now())
        self._seam("pass.read", offer_id)
        writes = [
            {
                "Update": {
                    "TableName": self.table,
                    "Key": encode({"PK": pk, "SK": sk}),
                    "UpdateExpression": "SET #state = :passed, passReason = :reason,"
                    " respondedAt = :now REMOVE GSI4PK, GSI4SK",
                    "ConditionExpression": "#state = :pending",
                    "ExpressionAttributeNames": {"#state": "state"},
                    "ExpressionAttributeValues": encode(
                        {":passed": "PASSED", ":pending": "PENDING", ":reason": reason, ":now": at}
                    ),
                    "ReturnValuesOnConditionCheckFailure": "ALL_OLD",
                }
            },
            {
                "Update": {
                    "TableName": self.table,
                    "Key": encode({"PK": pk, "SK": "META"}),
                    "UpdateExpression": "SET updatedAt = :now ADD eventSeq :one",
                    "ConditionExpression": "attribute_exists(PK)",
                    "ExpressionAttributeValues": encode({":now": at, ":one": 1}),
                }
            },
        ]
        for attempt in range(MAX_CONFLICT_RETRIES + 1):
            try:
                self.client.transact_write_items(TransactItems=writes)
            except self.client.exceptions.TransactionCanceledException as exc:
                cancel = exc.response.get("CancellationReasons", [])
                codes = [r.get("Code") for r in cancel]
                if "TransactionConflict" in codes and attempt < MAX_CONFLICT_RETRIES:
                    self.clock.sleep(uniform(0.02, 0.04) * 2 ** (attempt + 1))
                    continue
                if codes[:1] != ["ConditionalCheckFailed"]:
                    raise
                state = _plain(cancel[0].get("Item")).get("state", "MISSING")
                return PassResult(False, state)
            _log(
                "offer.passed",
                offerId=offer_id,
                caseId=case_id,
                volunteerId=volunteer_id,
                reason=reason,
            )
            return PassResult(True, "PASSED")
        raise ClaimConflict(offer_id)

    # -- expire round (§7.3) ------------------------------------------------------------

    def expire_round(
        self, case_id: str, epoch: int, round_no: int, now: datetime | None = None
    ) -> ExpireResult:
        """`SET state = EXPIRED IF state = PENDING AND expiresAt <= :now` for each offer."""
        at = stamp(now or self.clock.now())
        expired, not_due = [], []
        for item in self._query(f"CASE#{case_id}", f"OFFER#{epoch}#{round_no}#"):
            if item.get("state") != "PENDING":
                continue
            volunteer_id = item["SK"].rsplit("#", 1)[1]
            offer_id = f"{case_id}.{epoch}.{round_no}.{volunteer_id}"
            self._seam("expire.read", offer_id)
            done = self._update_offer(
                item["PK"],
                item["SK"],
                {"state": "EXPIRED"},
                "#state = :pending AND expiresAt <= :now",
                {":now": at},
            )
            if done:
                _log("offer.expired", offerId=offer_id, caseId=case_id, volunteerId=volunteer_id)
                expired.append(Notice(volunteer_id, offer_id, "EXPIRED", "TIMEOUT"))
            elif str(item.get("expiresAt")) > at:
                not_due.append(offer_id)
        return ExpireResult(tuple(expired), tuple(not_due))


def sets_values(sets: dict[str, Any]) -> dict[str, Any]:
    return {f":{k}": v for k, v in sets.items()}
