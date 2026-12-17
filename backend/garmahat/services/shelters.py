"""Absolute bed reports and claim-time shelter selection."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from garmahat.adapters.dynamo import CaseRepository, ConditionFailed, encode
from garmahat.contracts import BedUpdate, BedUpdateActor
from garmahat.services.case import stamp


@dataclass(frozen=True)
class BedResult:
    status: Literal["recorded", "capacity", "stale"]
    capacity: int


class ShelterService:
    def __init__(self, repo: CaseRepository, actor: BedUpdateActor | None = None) -> None:
        self.repo = repo
        self.actor = actor

    def record_beds(
        self,
        shelter_id: str,
        n: int,
        msg_time: datetime,
        source: Literal["text", "voice", "coordinator"],
    ) -> BedResult:
        pk = f"SHELTER#{shelter_id}"
        shelter = self.repo.read_item(pk)
        capacity = int(shelter["capacity"])
        if type(n) is not int or not 0 <= n <= 2000:
            return BedResult("capacity", capacity)
        if msg_time.utcoffset() is None or source not in {"text", "voice", "coordinator"}:
            raise ValueError("Expected an absolute report with a timezone")
        msg_time = msg_time.astimezone(UTC)
        at = stamp(msg_time)
        actor = self.actor
        if not actor and source != "coordinator" and shelter.get("caretakerId"):
            actor = BedUpdateActor(type="caretaker", id=shelter["caretakerId"])
        report = BedUpdate(
            shelter_id=shelter_id,
            kind="absolute",
            value=n,
            source=source,
            message_time=msg_time,
            recorded_at=self.repo.clock.now(),
            actor=actor or BedUpdateActor(type="system", id="shelters"),
            resulting_free_beds=n,
        )
        update = {
            "Update": {
                "TableName": self.repo.table,
                "Key": encode({"PK": pk, "SK": "META"}),
                "UpdateExpression": "SET freeBeds = :n, bedsUpdatedAt = :msgTime, bedsSource = :src",
                "ConditionExpression": "#capacity >= :n AND "
                "(attribute_not_exists(bedsUpdatedAt) OR bedsUpdatedAt < :msgTime)",
                "ExpressionAttributeNames": {"#capacity": "capacity"},
                "ExpressionAttributeValues": encode({":n": n, ":msgTime": at, ":src": source}),
            }
        }
        audit = self.repo.put(pk, f"BED#{at}", **report.model_dump(mode="json", exclude_none=True))
        try:
            self.repo.commit(update, audit)
        except ConditionFailed:
            current = self.repo.read_item(pk)
            limit = int(current["capacity"])
            if n > limit:
                return BedResult("capacity", limit)
            if current.get("bedsUpdatedAt", "") >= at:
                return BedResult("stale", limit)
            raise
        return BedResult("recorded", capacity)
