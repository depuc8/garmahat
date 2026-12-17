"""Claim, pass, expire and withdraw: the offer transactions of PLAN §7.2 and §7.3.

Every function is idempotent and every state change is a conditional write or one transaction.
Nothing here sends a message: results list who must be told, and the messenger lane does it.
Logs carry IDs only, never phone numbers, names or message text.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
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

log = logging.getLogger("garmahat.offers")

MAX_CONFLICT_RETRIES = 3
PASS_REASONS = ("too_far", "no_stock", "busy", "other")
TERMINAL = ("EXPIRED", "WITHDRAWN", "LOST_RACE", "PASSED")
Hook = Callable[[str, str], None]


class ClaimOutcome(StrEnum):
    WON = "WON"
    DUPLICATE = "DUPLICATE"
    LATE = "LATE"
    LOST_RACE = "LOST_RACE"
    CASE_GONE = "CASE_GONE"
    BUSY = "BUSY"
    OFF_DUTY = "OFF_DUTY"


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
    busy_short_ref: str | None = None  # BUSY: the case the volunteer already holds
    dispatch_epoch: int | None = None
    eta_s: int | None = None  # WON
    withdrawn: tuple[Notice, ...] = ()  # WON: the other offers retired, volunteers to thank
    # False when another actor retired the offer first and owns the volunteer's message.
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

    def claim(
        self,
        offer_id: str,
        volunteer_id: str,
        idempotency_key: str,
        actor: Actor,
        now: datetime | None = None,
    ) -> ClaimResult:
        case_id, _, _, offer_volunteer = parse_offer_id(offer_id)
        if volunteer_id != offer_volunteer:
            raise ValueError("offer belongs to another volunteer")
        if not can_transition("PENDING", "ACCEPTED", actor.type):
            raise ValueError(f"{actor.type} cannot accept an offer")
        now = now or self.clock.now()
        for attempt in range(1, MAX_CONFLICT_RETRIES + 2):
            result = self._claim_once(offer_id, volunteer_id, idempotency_key, actor, now, attempt)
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
    ) -> ClaimResult | None:
        """One read and one transaction. None means a transaction conflict: retry."""
        case_id, epoch, _, _ = parse_offer_id(offer_id)
        pk, offer_sk = offer_key(offer_id)
        offer = self._get(pk, offer_sk)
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
            _log("claim.duplicate", offerId=offer_id, caseId=case_id, volunteerId=volunteer_id)
            return ClaimResult(ClaimOutcome.DUPLICATE, **base)
        case = self._get(pk)
        self._seam("claim.read", offer_id)

        at = stamp(now)
        rank_key = f"{case.get('queueRank', 2)}#{case.get('createdAt', at)}"
        eta = _eta(offer)
        writes = self._claim_writes(offer, case, offer_id, volunteer_id, key, actor, at, rank_key)
        try:
            self.client.transact_write_items(
                TransactItems=writes, ClientRequestToken=request_token(offer_id, key)
            )
        except self.client.exceptions.TransactionCanceledException as exc:
            reasons = _Reasons(
                tuple(r.get("Code", "") for r in exc.response.get("CancellationReasons", [])),
                tuple(_plain(r.get("Item")) for r in exc.response.get("CancellationReasons", [])),
            )
            if "TransactionConflict" in reasons.codes:
                return None
            return self._lost(reasons, base, offer, case, now)
        except self.client.exceptions.TransactionInProgressException:
            return None
        except self.client.exceptions.IdempotentParameterMismatchException:
            # The same offer and key already committed with another timestamp: a duplicate tap.
            if self._get(pk, offer_sk).get("state") == "ACCEPTED":
                _log("claim.duplicate", offerId=offer_id, caseId=case_id, volunteerId=volunteer_id)
                return ClaimResult(ClaimOutcome.DUPLICATE, **base)
            return None
        _log("claim.won", offerId=offer_id, caseId=case_id, volunteerId=volunteer_id, epoch=epoch)
        notices = self._withdraw_after_win(case_id, offer_id, volunteer_id)
        return ClaimResult(ClaimOutcome.WON, **base, eta_s=eta, withdrawn=notices)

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
    ) -> list[dict]:
        case_id, epoch, _, _ = parse_offer_id(offer_id)
        pk, offer_sk = offer_key(offer_id)
        # Items 1-3 return the old item on failure so the cancel reason can be mapped.
        ask = {"ReturnValuesOnConditionCheckFailure": "ALL_OLD"}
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
                " AND attribute_not_exists(activeAssignment) AND dispatchEpoch = :e",
                "ExpressionAttributeNames": {"#state": "state"},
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
                ),
                **ask,
            }
        }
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
                        ":city": offer.get("cityId", case.get("cityId")),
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
                        "action": "CLAIMED",
                        "fromState": case.get("state"),
                        "toState": "ASSIGNED",
                        "cause": offer_id,
                        "idempotencyKey": key,
                    }
                ),
            }
        }
        return [accept, assign_case, take_volunteer, assignment, event]

    def _lost(
        self, reasons: _Reasons, base: dict, offer: dict, case: dict, now: datetime
    ) -> ClaimResult:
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
            sets = {"state": state, **attrs}
            return self._update_offer(pk, offer_sk, sets, "#state = :pending")

        index, old = failed[0], reasons.items[failed[0]]
        if index == 0:
            if not old:
                raise OfferNotFound(offer_id)
            state = old.get("state")
            if state == "ACCEPTED":
                _log("claim.duplicate", **ids)
                return ClaimResult(ClaimOutcome.DUPLICATE, **base)
            if state == "PENDING":  # Accepted after expiry, before the timer ran.
                retire("EXPIRED")
            _log("claim.late", **ids, offerState=state)
            return ClaimResult(ClaimOutcome.LATE, **base)
        if index == 1:
            epoch = base["dispatch_epoch"]
            winner = old.get("assignedVolunteerId")
            taken = "activeAssignment" in old and old.get("dispatchEpoch") == epoch
            if taken and old.get("state") in ("ASSIGNED", "ON_SITE") and winner != volunteer_id:
                name = self._get(f"VOL#{winner}").get("name", "")
                notify = retire("LOST_RACE", respondedAt=stamp(now))
                _log("claim.lost_race", **ids, winnerId=winner, reasons=shown)
                first = name.split()[0] if name.split() else None
                return ClaimResult(
                    ClaimOutcome.LOST_RACE, **base, winner_first_name=first, notify=notify
                )
            if taken and winner == volunteer_id:  # Won on another offer of this case.
                notify = retire("WITHDRAWN", withdrawReason="CASE_TAKEN")
                _log("claim.duplicate", **ids)
                return ClaimResult(ClaimOutcome.DUPLICATE, **base, notify=notify)
            notify = retire("WITHDRAWN", withdrawReason="CASE_GONE")
            _log("claim.case_gone", **ids, caseState=old.get("state"), reasons=shown)
            return ClaimResult(ClaimOutcome.CASE_GONE, **base, notify=notify)
        if old and old.get("activeCount", 0) >= old.get("maxActive", 1):
            held = old.get("activeCaseId")
            short_ref = self._get(f"CASE#{held}").get("shortRef") if held else None
            notify = retire("WITHDRAWN", withdrawReason="BUSY")
            _log("claim.busy", **ids, busyCaseId=held, reasons=shown)
            return ClaimResult(ClaimOutcome.BUSY, **base, busy_short_ref=short_ref, notify=notify)
        if old and old.get("onDuty") is not True:
            notify = retire("WITHDRAWN", withdrawReason="OFF_DUTY")
            _log("claim.off_duty", **ids, reasons=shown)
            return ClaimResult(ClaimOutcome.OFF_DUTY, **base, notify=notify)
        # Item 3 failed on the city check, or the volunteer item is missing: bad data.
        raise ClaimInvariantError(f"{offer_id}: volunteer item missing or in another city")

    def _withdraw_after_win(self, case_id: str, won_offer_id: str, volunteer_id: str) -> tuple:
        """Retire the case's other pending offers and the winner's other pending offers."""
        notices = self.withdraw_case_offers(case_id, "CASE_TAKEN", except_offer_id=won_offer_id)
        mine = self.withdraw_volunteer_offers(volunteer_id, "VOLUNTEER_BUSY", except_case=case_id)
        return (*notices, *mine)

    # -- withdraw (§7.3) ----------------------------------------------------------------

    def withdraw(self, offer_id: str, reason: str) -> bool:
        """`SET state = WITHDRAWN, withdrawReason IF state = PENDING`. True if it applied."""
        pk, sk = offer_key(offer_id)
        self._seam("withdraw.read", offer_id)
        ok = self._update_offer(
            pk, sk, {"state": "WITHDRAWN", "withdrawReason": reason}, "#state = :pending"
        )
        if ok:
            _log("offer.withdrawn", offerId=offer_id, reason=reason)
        return ok

    def _withdraw_all(self, offers: list[dict], reason: str) -> tuple[Notice, ...]:
        notices = []
        for item in offers:
            if item.get("state") != "PENDING":
                continue
            parts = item["SK"].removeprefix("OFFER#").split("#", 2)
            volunteer_id = parts[2]
            offer_id = ".".join([item["PK"].removeprefix("CASE#"), *parts])
            if self.withdraw(offer_id, reason):
                notices.append(Notice(volunteer_id, offer_id, "WITHDRAWN", reason))
        return tuple(notices)

    def withdraw_case_offers(
        self, case_id: str, reason: str, except_offer_id: str | None = None
    ) -> tuple[Notice, ...]:
        """Withdraw every PENDING offer of a case (after a win, cancel or merge)."""
        offers = self._query(f"CASE#{case_id}", "OFFER#")
        keep = offer_key(except_offer_id)[1] if except_offer_id else None
        return self._withdraw_all([o for o in offers if o["SK"] != keep], reason)

    def withdraw_volunteer_offers(
        self, volunteer_id: str, reason: str, except_case: str | None = None
    ) -> tuple[Notice, ...]:
        """Withdraw a volunteer's PENDING offers through GSI4 (went off duty, or just assigned)."""
        rows = self._pages(
            {
                "TableName": self.table,
                "IndexName": "GSI4",
                "KeyConditionExpression": "GSI4PK = :p",
                "ExpressionAttributeValues": encode({":p": f"VOLPENDING#{volunteer_id}"}),
            }
        )
        rows = [r for r in rows if r["PK"] != f"CASE#{except_case}"]
        return self._withdraw_all(rows, reason)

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
