"""Real-table volunteer conversations, shared by chat and AppSync."""

import math
import re
from typing import Any

from ulid import ULID

from garmahat.adapters.delivery import deliver_once
from garmahat.adapters.dynamo import CaseRepository, ConditionFailed, encode
from garmahat.contracts import EventEnvelope, ItemsGivenItem, Outcome
from garmahat.contracts.claim import Actor
from garmahat.domain.entities import Case
from garmahat.services import dispatch, intake, messenger, outcomes, workflow
from garmahat.services.case import CaseService, stamp
from garmahat.services.offers import (
    ClaimOutcome,
    ClaimResult,
    OfferService,
    offer_key,
    parse_offer_id,
)
from garmahat.services.routing import StraightLineMatrix

REASONS = {"FAR": "too_far", "STOCK": "no_stock", "BUSY": "busy", "OTHER": "other"}
NOTICES = {
    ClaimOutcome.LOST_RACE: "lost_race",
    ClaimOutcome.OFFER_EXPIRED: "expired",
    ClaimOutcome.OFFER_WITHDRAWN: "withdrawn",
    ClaimOutcome.CASE_CLOSED: "case_gone",
    ClaimOutcome.AT_CAPACITY: "busy",
    ClaimOutcome.NOT_ON_DUTY: "off_duty",
}
OFFER_ID = re.compile(r"[\w-]+\.[1-9][0-9]*\.(?:0|[1-9][0-9]*)\.[\w-]+", re.ASCII)


def summary(meta: dict) -> dict:
    # Only configured need codes and counts. No reporter text, landmark or transcript.
    needs = [{"item": n["item"], "quantity": int(n["quantity"])} for n in meta.get("needs", [])]
    text = ", ".join(f"{n['quantity']} × {n['item'].replace('_', ' ')}" for n in needs)
    return {
        "caseRef": meta["shortRef"],
        "needs": needs,
        "summary": text or "Cold-weather assistance",
    }


def case_view(meta: dict) -> dict:
    point = {k: float(meta["location"]["point"][k]) for k in ("lat", "lng")}
    url = "https://www.google.com/maps/dir/?api=1&destination={lat},{lng}".format(**point)
    return dict(
        summary(meta), caseId=meta["caseId"], state=meta["state"], point=point, directionsUrl=url
    )


def minutes(seconds: int) -> str:
    return str(max(1, math.ceil(seconds / 60)))


class Conversations:
    def __init__(self, repo: CaseRepository, table: Any) -> None:
        self.repo, self.table = repo, table
        self.offers = OfferService(repo)

    def _tell(self, vid: str, oid: str, key: str, **params: str) -> str:
        cid, epoch, number, _ = parse_offer_id(oid)
        params.update(case_id=cid, epoch=str(epoch), round=str(number), volunteer_id=vid)
        if ref := self.repo.read(cid).get("shortRef"):
            params.setdefault("case_ref", ref)
        vol = self.repo.read_item(f"VOL#{vid}")
        party = vol.get("party") or {"id": vid, "channel": "web"}
        return messenger.contact(self.table, party, "volunteer", "volunteer." + key, oid, params)

    def _report(self, meta: dict, assignment: dict, key: str) -> None:
        params = {"case_id": meta["caseId"], "case_ref": meta["shortRef"]}
        if key != "closed":
            vol = self.repo.read_item("VOL#" + assignment["volunteerId"])
            params.update(name=vol["name"].split()[0], minutes=minutes(assignment["etaS"]))
        for link in self.repo.query(meta["PK"], "REPORTER#"):
            party = {"channel": link["channel"], "id": link["SK"].removeprefix("REPORTER#")}
            if party["channel"] != "web":
                messenger.contact(
                    self.table,
                    party,
                    "reporter",
                    "reporter." + key,
                    assignment["offerId"],
                    params,
                    outcomes=meta.get("outcomes") if key == "closed" else None,
                )

    def _signal(self, cid: str, action: str) -> None:
        # A retry after a committed transaction can finish a failed callback.
        deliver_once(self.table, "OUTMSG#signal:" + action, lambda: workflow.request_signal(cid))

    def send_round(self, meta: dict) -> None:
        if meta["mode"] != "real" or not meta.get("roundUntil"):
            return
        prefix = f"OFFER#{meta['dispatchEpoch']}#{meta['round']}#"
        for o in self.repo.query(meta["PK"], prefix):
            if (
                o["mode"] == "real"
                and o["state"] == "PENDING"
                and o["expiresAt"] > stamp(self.repo.clock.now())
            ):
                rank = o["ranking"]
                self._tell(
                    o["volunteerId"],
                    o["offerId"],
                    "offer",
                    need=summary(meta)["summary"],
                    place=f"{rank['distanceM']} m",
                    minutes=minutes(rank["travelTimeS"]),
                )

    def pending(self, vid: str) -> list[dict]:
        result = []
        for index in self.repo.query(f"VOLPENDING#{vid}", "", index="GSI4"):
            # Recheck the base table because the index can lag a claim.
            o = self.repo.read_item(index["PK"], index["SK"])
            if (
                o.get("state") != "PENDING"
                or o["mode"] != "real"
                or o["volunteerId"] != vid
                or o["expiresAt"] <= stamp(self.repo.clock.now())
            ):
                continue
            meta = self.repo.read(o["caseId"])
            if (
                meta.get("mode") == "real"
                and meta["state"] in ("DISPATCHING", "ESCALATED")
                and meta["dispatchEpoch"] == o["dispatchEpoch"]
                and o["round"] in (0, meta.get("round"))
            ):
                rank = o["ranking"]
                result.append(
                    dict(
                        summary(meta),
                        offerId=o["offerId"],
                        level=meta["urgencyLevel"],
                        expiresAt=o["expiresAt"],
                        drill=False,
                        etaS=int(rank["travelTimeS"]),
                        distanceM=int(rank["distanceM"]) if "distanceM" in rank else None,
                    )
                )
        return result

    def respond(
        self, vid: str, oid: str, accept: bool, request: str, reason: str | None = None
    ) -> dict:
        if not OFFER_ID.fullmatch(oid) or not request:
            raise PermissionError
        cid, _, _, owner = parse_offer_id(oid)
        if owner != vid:
            raise PermissionError
        offer = self.repo.read_item(*offer_key(oid))
        if offer.get("mode") != "real" or offer["volunteerId"] != vid:
            raise PermissionError
        meta = self.repo.read(cid)
        if meta.get("mode") != "real":
            raise PermissionError
        if not accept:
            passed = self.offers.pass_offer(oid, vid, (reason or "OTHER").lower())
            if passed.offer_state == "PASSED":
                self._signal(cid, oid + ":pass")
                return {
                    "outcome": "PASSED",
                    "message": self._tell(vid, oid, "passed" if reason else "pass_reason"),
                }
            expired = passed.offer_state == "EXPIRED"
            return {
                "outcome": "OFFER_EXPIRED" if expired else "OFFER_WITHDRAWN",
                "message": self._tell(vid, oid, "expired" if expired else "withdrawn"),
            }

        claim = self.offers.claim(oid, vid, request, Actor(type="volunteer", id=vid))
        return self.finish_claim(claim)

    def finish_claim(self, claim: ClaimResult) -> dict:
        """Deliver the same idempotent callbacks for dashboard, chat and web claims."""
        oid, vid = claim.offer_id, claim.volunteer_id
        cid, epoch = claim.case_id, claim.dispatch_epoch
        outcome = claim.outcome
        if outcome in (ClaimOutcome.WON, ClaimOutcome.ALREADY_WON):
            meta = self.repo.read(cid)
            assignment = self.repo.read(cid, f"ASSIGN#{epoch}")
            if (
                outcome == ClaimOutcome.ALREADY_WON
                and assignment.get("volunteerId") == vid
                and assignment.get("offerId") != oid
            ):
                # The winning offer owns delivery, even if an automatic tap beats its sweep.
                return {"outcome": outcome.value, "message": ""}
            if (
                meta.get("activeAssignment") == epoch
                and meta.get("assignedVolunteerId") == vid
                and meta["state"] == "ASSIGNED"
                and assignment["offerId"] == oid
            ):
                self._signal(cid, oid + ":won")
                message = self._tell(vid, oid, "assignment", place=case_view(meta)["directionsUrl"])
                self._report(meta, assignment, "claim_eta")
            else:
                message = self._tell(vid, oid, "claim_late")
            # The sweep may have committed before a failed signal or delivery.
            if outcome == ClaimOutcome.ALREADY_WON and assignment.get("offerId") == oid:
                for other in self.repo.query(meta["PK"], f"OFFER#{epoch}#"):
                    if (
                        other.get("withdrawReason") == "CASE_TAKEN"
                        and other.get("noticed")
                        and other["volunteerId"] != vid
                    ):
                        self._tell(other["volunteerId"], other["offerId"], "lost_race")
            for notice in claim.withdrawn:
                # The manual winner may also have had an automatic offer for this case.
                if notice.reason == "CASE_TAKEN" and notice.volunteer_id == vid:
                    continue
                key = "lost_race" if notice.reason == "CASE_TAKEN" else "withdrawn"
                self._tell(notice.volunteer_id, notice.offer_id, key)
        elif claim.notify:
            message = self._tell(vid, oid, NOTICES[outcome])
        else:
            # The winner's sweep already owns delivery for a withdrawn offer.
            saved = self.repo.read_item(*offer_key(oid))
            key = "lost_race" if saved.get("withdrawReason") == "CASE_TAKEN" else NOTICES[outcome]
            message = messenger.CATALOGUE["volunteer." + key]["en"]
        return {"outcome": outcome.value, "message": message}

    def reason(self, oid: str, code: str) -> None:
        pk, sk = offer_key(oid)
        try:
            self.table.update_item(
                Key={"PK": pk, "SK": sk},
                UpdateExpression="SET passReason=:r, reasonChosen=:yes",
                ConditionExpression="#s=:passed AND #m=:real AND passReason=:other"
                " AND attribute_not_exists(reasonChosen)",
                ExpressionAttributeNames={"#s": "state", "#m": "mode"},
                ExpressionAttributeValues={
                    ":r": REASONS[code],
                    ":yes": True,
                    ":passed": "PASSED",
                    ":real": "real",
                    ":other": "other",
                },
            )
        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            return

    def assignment(self, vid: str, cid: str, action: str = "", epoch: int | None = None) -> dict:
        meta = self.repo.read(cid)
        if action == "RELEASE" and meta.get("mode") == "real" and epoch is not None:
            previous = self.repo.read(cid, f"ASSIGN#{epoch}")
            if (
                previous.get("volunteerId") == vid
                and previous.get("releasedAt")
                and meta["dispatchEpoch"] == epoch + 1
            ):
                intake.start_epoch(cid, epoch + 1)
                return {}
        if (
            meta.get("mode") != "real"
            or meta.get("assignedVolunteerId") != vid
            or meta["state"] not in ("ASSIGNED", "ON_SITE")
            or meta["activeAssignment"] != meta["dispatchEpoch"]
            or (epoch is not None and epoch != meta["activeAssignment"])
        ):
            raise PermissionError
        if not action:
            return case_view(meta)
        if action not in ("REACHED", "CANTFIND", "RELEASE"):
            raise ValueError("Unsupported assignment action")
        case = Case.model_validate(meta)
        epoch = case.dispatch_epoch
        sk = f"ASSIGN#{epoch}"
        row = self.repo.read(cid, sk)
        if row.get("volunteerId") != vid:
            raise PermissionError
        oid = row["offerId"]
        release = action == "RELEASE"
        if case.state == "ASSIGNED" or release:
            self._transition(case, row, action)
            if release:
                intake.start_epoch(cid, epoch + 1)
                return {}
            meta, row = self.repo.read(cid), self.repo.read(cid, sk)
            if meta["state"] != "ON_SITE" or meta.get("activeAssignment") != epoch:
                raise PermissionError
        self._signal(cid, oid + ":reached")
        if row.get("arrivalAction") == "REACHED":
            self._report(meta, row, "reached")
            self._tell(vid, oid, "arrived")
            self._tell(vid, oid, "outcome")
        else:
            self._tell(vid, oid, "cant_find")
        return case_view(meta)

    def record_outcome(
        self,
        vid: str,
        cid: str,
        codes: list[str],
        *,
        epoch: int | None = None,
        items: list[dict] | None = None,
        shelter_id: str | None = None,
        note: str | None = None,
    ) -> dict:
        chat = epoch is not None
        for attempt in range(3):
            meta = self.repo.read(cid)
            if meta.get("mode") != "real":
                raise PermissionError
            case = Case.model_validate(meta)
            if epoch is None:
                epoch = case.dispatch_epoch
            if epoch != case.dispatch_epoch:
                raise PermissionError
            row = self.repo.read(cid, f"ASSIGN#{epoch}")
            if row.get("volunteerId") != vid:
                raise PermissionError
            # Retries after a committed transaction can finish either delivery.
            if case.state == "RESOLVED" and row.get("completedAt"):
                break
            if (
                case.state != "ON_SITE"
                or case.active_assignment != epoch
                or case.assigned_volunteer_id != vid
                or row.get("completedAt")
                or row.get("releasedAt")
            ):
                raise PermissionError
            try:
                quantities = outcomes.reported_items(case, codes, items)
                shelter = (
                    outcomes.shelter_details(
                        self.repo, meta, shelter_id or row.get("recommendedShelterId")
                    )
                    if "TAKEN_TO_SHELTER" in codes
                    else None
                )
            except outcomes.MissingDetails:
                if not chat:
                    raise
                self._tell(vid, row["offerId"], "outcome_details")
                return case_view(meta)
            outcome = Outcome(
                case_id=cid,
                dispatch_epoch=epoch,
                volunteer_id=vid,
                codes=codes,
                items_given=[ItemsGivenItem(item=k, quantity=q) for k, q in quantities.items()]
                or None,
                shelter=shelter,
                note=note,
                recorded_at=self.repo.clock.now(),
                source="whatsapp" if chat else "web",
            )
            try:
                outcomes.complete(self.repo, case, row, outcome, fallback=attempt > 0)
            except ConditionFailed:
                # Recheck ownership and stock before retrying a cancelled transaction.
                if attempt == 2:
                    raise
                continue
            meta = self.repo.read(cid)
            break
        if sid := row.get("recommendedShelterId"):
            arrival = self.repo.read(cid, "ARRIVAL#" + sid)
            if arrival.get("state") == "NOTIFIED":
                site = self.repo.read_item("SHELTER#" + sid)
                matrix = StraightLineMatrix(dispatch.settings()["speedsMps"])
                [route] = matrix.routes("walking", [meta["location"]["point"]], site["location"])
                messenger.contact(
                    self.table,
                    site["caretakerParty"],
                    "caretaker",
                    "volunteer.arrival",
                    row["offerId"],
                    {
                        "case_id": cid,
                        "shelter_id": sid,
                        "shelter": site["name"],
                        "count": str(arrival["people"]),
                        "needs": summary(meta)["summary"],
                        "minutes": minutes(route.seconds),
                    },
                )
        if chat:
            self._tell(vid, row["offerId"], "outcome_recorded")
        self._signal(cid, row["offerId"] + ":resolved")
        self._report(meta, row, "closed")
        return case_view(meta)

    def _transition(self, case: Case, row: dict, action: str) -> None:
        cid, vid, oid = case.case_id, row["volunteerId"], row["offerId"]
        release = action == "RELEASE"
        now = self.repo.clock.now()
        event = EventEnvelope(
            spec_version="1.0",
            event_id=str(ULID()),
            type="case.release" if release else "case.reached",
            occurred_at=now,
            source="volunteer",
            mode="real",
            city_id=case.city_id,
            actor={"type": "volunteer", "ref": vid},
            correlation={"case_id": cid},
            idempotency_key=f"{oid}:{action}",
            payload={"case_id": cid},
        )

        def update(pk: str, sort: str, change: str, guard: str, values: dict) -> dict:
            return {
                "Update": {
                    "TableName": self.repo.table,
                    "Key": encode({"PK": pk, "SK": sort}),
                    "UpdateExpression": change,
                    "ConditionExpression": guard,
                    "ExpressionAttributeValues": encode(values),
                }
            }

        field = "releasedAt" if release else "reachedAt"
        detail = "releaseReason" if release else "arrivalAction"
        writes = [
            update(
                row["PK"],
                row["SK"],
                f"SET {field}=:at, {detail}=:action",
                f"volunteerId=:v AND attribute_not_exists({field}) AND attribute_not_exists(completedAt)",
                {":v": vid, ":at": stamp(now), ":action": action},
            )
        ]
        if release:
            writes.append(
                update(
                    f"VOL#{vid}",
                    "META",
                    "SET activeCount=activeCount - :one REMOVE activeCaseId",
                    "activeCaseId=:cid AND activeCount>:zero",
                    {":cid": cid, ":one": 1, ":zero": 0},
                )
            )
        try:
            CaseService(self.repo).transition(
                case, event, "DISPATCHING" if release else "ON_SITE", related=tuple(writes)
            )
        except ConditionFailed:
            if not self.repo.read(cid, row["SK"]).get(field):
                raise
