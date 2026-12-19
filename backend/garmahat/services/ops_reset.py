"""Walkthrough reset (dev stage only): put the demo back to its seeded state.

Every change is a conditional write or a transaction, retried on a concurrent change.
Cases close through CaseService, so the audit trail and invariants match a coordinator
closing them by hand. Counts only are returned and logged: no phones, no text.
"""

import json
import logging
from collections.abc import Iterator
from typing import Any

from boto3.dynamodb.types import TypeDeserializer
from ulid import ULID

from garmahat.adapters.dynamo import CaseRepository, ConditionFailed, encode
from garmahat.contracts import BedUpdate, EventEnvelope
from garmahat.domain.case_transitions import OPEN
from garmahat.domain.entities import Case
from garmahat.domain.seed_values import SEED_BAG, seed_free_beds
from garmahat.services.case import CaseService, stamp

log = logging.getLogger(__name__)
REASON = "WALKTHROUGH_RESET"
ACTOR = "ops-reset"
ATTEMPTS = 4


class OpsReset:
    def __init__(self, repo: CaseRepository, states: Any, machine_arn: str) -> None:
        self.repo, self.states, self.machine_arn = repo, states, machine_arn
        self.counts = dict.fromkeys(
            (
                "casesClosed",
                "offersWithdrawn",
                "volunteersFreed",
                "bagsRefilled",
                "bedsReset",
                "simMessagesDeleted",
                "executionsStopped",
            ),
            0,
        )

    def run(self) -> dict[str, int]:
        closed = [cid for row in self._scan("CASE#") if (cid := self._close_case(row))]
        self.counts["executionsStopped"] = self._stop_executions(closed)
        for row in self._scan("VOL#"):
            self._reset_volunteer(row["PK"])
        for row in self._scan("SHELTER#"):
            self._reset_beds(row["PK"])
        self._clear_sim_threads()
        log.info("ops.walkthrough_reset %s", json.dumps(self.counts))
        return self.counts

    def _scan(self, prefix: str) -> Iterator[dict]:
        pages = self.repo.client.get_paginator("scan").paginate(
            TableName=self.repo.table,
            FilterExpression="begins_with(PK, :p) AND SK = :meta",
            ExpressionAttributeValues=encode({":p": prefix, ":meta": "META"}),
            ConsistentRead=True,
        )
        decoder = TypeDeserializer()
        for page in pages:
            for row in page["Items"]:
                yield {k: decoder.deserialize(v) for k, v in row.items()}

    def _update(
        self, pk: str, sk: str, change: str, guard: str, values: dict, names: dict | None = None
    ) -> dict:
        update = {
            "TableName": self.repo.table,
            "Key": encode({"PK": pk, "SK": sk}),
            "UpdateExpression": change,
            "ConditionExpression": guard,
            "ExpressionAttributeValues": encode(values),
        }
        if names:
            update["ExpressionAttributeNames"] = names
        return {"Update": update}

    def _close_case(self, row: dict) -> str | None:
        if row.get("state") not in OPEN or row.get("mode", "real") != "real":
            return None
        cid = row["caseId"]
        for _ in range(ATTEMPTS):
            meta = self.repo.read(cid)
            if meta.get("state") not in OPEN:
                return None
            case = Case.model_validate(meta)
            now = self.repo.clock.now()
            at = stamp(now)
            writes, withdrawn = [], 0
            for offer in self.repo.query(f"CASE#{cid}", "OFFER#"):
                if offer["state"] == "PENDING":
                    withdrawn += 1
                    writes.append(
                        self._update(
                            offer["PK"],
                            offer["SK"],
                            "SET #s = :withdrawn, withdrawReason = :why REMOVE GSI4PK, GSI4SK",
                            "#s = :pending",
                            {
                                ":withdrawn": "WITHDRAWN",
                                ":why": "CASE_CLOSED",
                                ":pending": "PENDING",
                            },
                            {"#s": "state"},
                        )
                    )
            freed = False
            if case.state in ("ASSIGNED", "ON_SITE"):
                assignment = self.repo.read(cid, f"ASSIGN#{case.active_assignment}")
                if assignment and not assignment.get("releasedAt"):
                    writes.append(
                        self._update(
                            assignment["PK"],
                            assignment["SK"],
                            "SET releasedAt = :at, releaseReason = :why",
                            "attribute_not_exists(releasedAt) AND attribute_not_exists(completedAt)",
                            {":at": at, ":why": REASON},
                        )
                    )
                vol = self.repo.read_item(f"VOL#{case.assigned_volunteer_id}")
                if vol.get("activeCaseId") == cid and int(vol.get("activeCount", 0)) > 0:
                    freed = True
                    writes.append(
                        self._update(
                            vol["PK"],
                            "META",
                            "SET activeCount = activeCount - :one REMOVE activeCaseId",
                            "activeCaseId = :c AND activeCount > :zero",
                            {":c": cid, ":one": 1, ":zero": 0},
                        )
                    )
                if not writes:  # CaseService wants a companion write for assigned cases.
                    check = {
                        "TableName": self.repo.table,
                        "Key": encode({"PK": f"CASE#{cid}", "SK": "META"}),
                    }
                    check["ConditionExpression"] = "attribute_exists(PK)"
                    writes.append({"ConditionCheck": check})
            event = EventEnvelope(
                spec_version="1.0",
                event_id=str(ULID()),
                type="ops.walkthrough_reset",
                occurred_at=now,
                source="ops.reset",
                mode=case.mode,
                city_id=case.city_id,
                actor={"type": "coordinator", "ref": ACTOR},
                correlation={"case_id": cid},
                idempotency_key=f"{cid}:{REASON}:{case.version}",
                payload={"case_id": cid},
            )
            try:
                result = CaseService(self.repo).transition(
                    case,
                    event,
                    "CANCELLED",
                    reason="COORDINATOR_CLOSED",
                    related=tuple(writes),
                    note=REASON,
                )
            except ConditionFailed:
                continue  # Something changed under us: re-read and decide again.
            if result.state != "CANCELLED":
                continue
            self.counts["casesClosed"] += 1
            self.counts["offersWithdrawn"] += withdrawn
            self.counts["volunteersFreed"] += freed
            return cid
        raise RuntimeError("case kept changing; run the reset again")

    def _stop_executions(self, closed: list[str]) -> int:
        if not closed:
            return 0
        names = tuple(f"{cid}-" for cid in closed)
        stopped = 0
        pages = self.states.get_paginator("list_executions").paginate(
            stateMachineArn=self.machine_arn, statusFilter="RUNNING"
        )
        for page in pages:
            for run in page["executions"]:
                if not run["name"].startswith(names):
                    continue
                try:
                    self.states.stop_execution(executionArn=run["executionArn"], cause=REASON)
                except self.states.exceptions.ExecutionDoesNotExist:
                    continue
                stopped += 1
        return stopped

    def _reset_volunteer(self, pk: str) -> None:
        for _ in range(ATTEMPTS):
            vol = self.repo.read_item(pk)
            if not vol:
                return
            has_bag = "bag" in vol
            current = {k: int(v) for k, v in vol.get("bag", {}).items()}
            deltas = {
                item: SEED_BAG.get(item, 0) - current.get(item, 0)
                for item in SEED_BAG.keys() | current.keys()
                if SEED_BAG.get(item, 0) != current.get(item, 0)
            }
            bag_off = bool(deltas) or (not has_bag and bool(SEED_BAG))
            count = vol.get("activeCount")
            drift = count != 0 or "activeCaseId" in vol or "escortCaseId" in vol
            if not bag_off and not drift:
                return
            sets, remove, guard = [], [], []
            values: dict[str, Any] = {}
            if bag_off:
                sets.append("bag = :seed")
                values[":seed"] = dict(SEED_BAG)
                if has_bag:
                    guard.append("bag = :was")
                    values[":was"] = vol["bag"]
                else:
                    guard.append("attribute_not_exists(bag)")
            if drift:
                sets.append("activeCount = :zero")
                values[":zero"] = 0
                if count is None:
                    guard.append("attribute_not_exists(activeCount)")
                else:
                    guard.append("activeCount = :count")
                    values[":count"] = count
                if "escortCaseId" in vol:
                    remove.append("escortCaseId")
                    guard.append("escortCaseId = :escort")
                    values[":escort"] = vol["escortCaseId"]
                if "activeCaseId" in vol:
                    remove.append("activeCaseId")
                    guard.append("activeCaseId = :held")
                    values[":held"] = vol["activeCaseId"]
            expression = (
                "SET " + ", ".join(sets) + (" REMOVE " + ", ".join(remove) if remove else "")
            )
            now = self.repo.clock.now()
            at = stamp(now)
            writes = [self._update(pk, "META", expression, " AND ".join(guard), values)]
            for item, delta in sorted(deltas.items()):
                writes.append(
                    self.repo.put(
                        f"HOLDER#{pk}",
                        f"LEDGER#{at}#{ULID()}",
                        item=item,
                        qty=delta,
                        reason=REASON,
                        ref=ACTOR,
                        actor=ACTOR,
                        balanceAfter=SEED_BAG.get(item, 0),
                        at=at,
                    )
                )
            try:
                self.repo.commit(*writes)
            except ConditionFailed:
                continue
            self.counts["bagsRefilled"] += bag_off
            self.counts["volunteersFreed"] += drift
            return
        raise RuntimeError("volunteer kept changing; run the reset again")

    def _reset_beds(self, pk: str) -> None:
        for _ in range(ATTEMPTS):
            shelter = self.repo.read_item(pk)
            if "capacity" not in shelter:
                return
            seeded = seed_free_beds(shelter)
            now = self.repo.clock.now()
            at = stamp(now)
            guard = "freeBeds = :was" if "freeBeds" in shelter else "attribute_not_exists(freeBeds)"
            values: dict[str, Any] = {":at": at}
            if "freeBeds" in shelter:
                values[":was"] = shelter["freeBeds"]
            if (previous := shelter.get("bedsUpdatedAt")) is not None:
                guard += " AND bedsUpdatedAt = :previous"
                values[":previous"] = previous
            else:
                guard += " AND attribute_not_exists(bedsUpdatedAt)"
            if shelter.get("freeBeds") == seeded:
                if previous == at:
                    return
                try:
                    self.repo.commit(
                        self._update(pk, "META", "SET bedsUpdatedAt=:at", guard, values)
                    )
                except ConditionFailed:
                    continue
                return
            values.update({":free": seeded, ":src": "coordinator"})
            update = BedUpdate(
                shelter_id=str(shelter.get("id", pk.removeprefix("SHELTER#"))),
                kind="absolute",
                value=seeded,
                source="coordinator",
                parsed_by="system",
                message_time=now,
                recorded_at=now,
                actor={"type": "system", "id": ACTOR},
                resulting_free_beds=seeded,
                capacity=int(shelter["capacity"]),
            ).model_dump(mode="json", exclude_none=True)
            writes = [
                self._update(
                    pk,
                    "META",
                    "SET freeBeds = :free, bedsUpdatedAt = :at, bedsSource = :src",
                    guard,
                    values,
                ),
                self.repo.put(pk, f"BED#{at}", **update),
            ]
            try:
                self.repo.commit(*writes)
            except ConditionFailed:
                continue
            self.counts["bedsReset"] += 1
            return
        raise RuntimeError("shelter kept changing; run the reset again")

    def _clear_sim_threads(self) -> None:
        for phone in self.repo.query("SIMPHONES", "PHONE#"):
            pid = phone["SK"].removeprefix("PHONE#")
            keys = [
                {"PK": row["PK"], "SK": row["SK"]}
                for row in self.repo.query(f"SIMPHONE#{pid}", "MSG#")
            ]
            for start in range(0, len(keys), 25):
                chunk = keys[start : start + 25]
                requests = {
                    self.repo.table: [{"DeleteRequest": {"Key": encode(key)}} for key in chunk]
                }
                for _ in range(ATTEMPTS):
                    out = self.repo.client.batch_write_item(RequestItems=requests)
                    requests = out.get("UnprocessedItems") or {}
                    if not requests:
                        break
                else:
                    raise RuntimeError("simulator messages not deleted; run the reset again")
            self.counts["simMessagesDeleted"] += len(keys)
            # Inbound text re-detects the language; restore the seeded one for the next take.
            if language := phone.get("language"):
                self.repo.client.update_item(
                    TableName=self.repo.table,
                    Key=encode({"PK": f"SIMPHONE#{pid}", "SK": "META"}),
                    UpdateExpression="SET #lang = :lang",
                    ConditionExpression="attribute_exists(PK)",
                    ExpressionAttributeNames={"#lang": "language"},
                    ExpressionAttributeValues=encode({":lang": language}),
                )
