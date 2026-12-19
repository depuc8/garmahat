import re
from typing import Any

import boto3

from garmahat.contracts import InboundMessage
from garmahat.services import caretaker, messenger, parties, workflow
from garmahat.services.conversations import OFFER_ID, REASONS, Conversations
from garmahat.services.offers import AssignmentError

OUTCOME_CODES = {
    row["id"].split("|")[-1] for row in messenger.CATALOGUE["volunteer.outcome"]["rows"]
}


def button(service: Conversations, msg: InboundMessage, pepper: bytes, request: str) -> None:
    # This consumer only has the real table. Reject drill IDs before any reads.
    repo = service.repo
    if not msg.interactive:
        return
    match msg.interactive.id.split("|"):
        case ["O" | "Q" as prefix, "R", cid, epoch, number, vid, code]:
            oid = f"{cid}.{epoch}.{number}.{vid}"
            if not OFFER_ID.fullmatch(oid) or "." in vid or "." in cid:
                return
            if code not in (REASONS if prefix == "Q" else ("A", "P")):
                return
        case ["S" | "U" as prefix, "R", cid, epoch, code]:
            if code not in (OUTCOME_CODES if prefix == "U" else ("REACHED", "CANTFIND", "RELEASE")):
                return
            if not re.fullmatch(r"[\w-]+", cid, re.ASCII) or not re.fullmatch("[1-9][0-9]*", epoch):
                return
            vid = repo.read(cid, f"ASSIGN#{epoch}").get("volunteerId")
            if not vid:
                return
        case _:
            return
    sender, write = parties.resolve(service.table, repo, msg, pepper)
    target = repo.read_item("VOL#" + vid).get("party", {})
    if (
        sender.role != "volunteer"
        or target.get("id") != sender.id
        or target.get("channel") != sender.channel
    ):
        return
    repo.commit(write)
    try:
        if prefix == "S":
            service.assignment(vid, cid, code, int(epoch))
        elif prefix == "U":
            service.record_outcome(vid, cid, [code], epoch=int(epoch))
        elif prefix == "Q":
            service.reason(oid, code)
        else:
            service.respond(vid, oid, code == "A", request)
    except PermissionError:
        return


def resolve(service: Conversations, event: dict) -> Any:
    vid = (event.get("identity") or {}).get("username")
    if not vid:
        raise PermissionError
    args = event["arguments"]
    match event["info"]["fieldName"]:
        case "assignCase":
            identity = event["identity"]
            if not {"admin", "coordinator"}.intersection(identity.get("groups") or []):
                raise PermissionError
            try:
                claim = service.offers.assign_manual(
                    args["caseId"],
                    args["volunteerId"],
                    args["reason"],
                    identity.get("sub") or vid,
                    event["requestId"],
                )
            except AssignmentError as exc:
                return {"error": str(exc)}
            service.finish_claim(claim)
            return {"caseId": claim.case_id}
        case "promptBeds":
            if not {"admin", "coordinator", "staff"}.intersection(
                event["identity"].get("groups") or []
            ):
                raise PermissionError
            return caretaker.prompt(
                service.repo,
                service.table,
                args["shelterId"],
                event["identity"].get("sub") or vid,
                event["requestId"],
            )
        case "pendingOffers":
            return service.pending(vid)
        case "activeCase":
            cid = service.repo.read_item(f"VOL#{vid}").get("activeCaseId")
            return service.assignment(vid, cid) if cid else None
        case "respondToOffer":
            return service.respond(
                vid,
                args["offerId"],
                args["accept"],
                args["clientRequestId"],
                args.get("passReason") or "OTHER",
            )
        case "markReached":
            return service.assignment(vid, args["caseId"], "REACHED")
        case "recordOutcome":
            return service.record_outcome(
                vid,
                args["caseId"],
                args["codes"],
                items=args.get("itemsGiven"),
                shelter_id=args.get("shelterId"),
                note=args.get("note"),
            )
        case _:
            raise PermissionError


def handler(event: dict, context: object) -> Any:
    repo = workflow.repository()
    try:
        return resolve(Conversations(repo, boto3.resource("dynamodb").Table(repo.table)), event)
    except Exception:  # noqa: BLE001 - never return DynamoDB cancellation items
        raise RuntimeError("Volunteer request failed") from None
