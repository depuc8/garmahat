"""Atomic case events. Assignment, stock and offer owners supply companion writes."""

from datetime import datetime, timedelta

from garmahat.adapters.dynamo import CaseRepository, ConditionFailed
from garmahat.contracts import EventEnvelope
from garmahat.domain.case_transitions import OPEN, can_transition
from garmahat.domain.entities import Case, Outcome


def stamp(instant: datetime) -> str:
    # Fixed precision keeps comparisons in DynamoDB chronological across whole seconds.
    return instant.isoformat(timespec="microseconds").replace("+00:00", "Z")


class CaseService:
    def __init__(self, repo: CaseRepository) -> None:
        self.repo = repo

    def _event(
        self, case: Case, event: EventEnvelope, at: str, target: str, **details: str | None
    ) -> list[dict]:
        pk = f"CASE#{case.case_id}"
        details.update(at=at, actor=event.actor.type, actorId=event.actor.ref, action=event.type)
        details.update(toState=target, cause=event.correlation.causation_id)
        marker = self.repo.put(pk, f"EVENT_ID#{event.event_id}", at=at)
        return [marker, self.repo.put(pk, f"EVT#{at}#{event.event_id}", **details)]

    def _apply(self, case_id: str, writes: list[dict]) -> Case:
        try:
            self.repo.commit(*writes)
        except ConditionFailed as exc:
            if exc.args[0] != 0:  # First put is the durable event-id fence.
                raise
        return self.repo.get(case_id)

    def create(
        self,
        case_id: str,
        event: EventEnvelope,
        *,
        night: str,
        awaiting: str | None = None,
        location: dict | None = None,
        related: tuple[dict, ...] = (),
    ) -> Case:
        if self.repo.read(case_id, f"EVENT_ID#{event.event_id}"):
            return self.repo.get(case_id)
        case = Case(
            caseId=case_id,
            cityId=event.city_id,
            shortRef=self.repo.next_ref(),
            mode=event.mode,
            createdAt=self.repo.clock.now(),
            awaiting=awaiting,
        )
        item = case.model_dump(by_alias=True, mode="json", exclude_none=True)
        at = item["createdAt"] = stamp(case.created_at)
        if case.city_id:
            item.update(GSI1PK=f"OPEN#{case.city_id}", GSI1SK=f"{case.queue_rank}#{at}")
            item.update(GSI3PK=f"NIGHT#{case.city_id}#{night}", GSI3SK=at)
        writes = self._event(case, event, at, "NEW", fromState=None)
        writes.append(self.repo.put(f"REF#{case.short_ref}", caseId=case_id))
        item.update(type="Case", night=night, unassignedSince=at)
        if event.type == "case.created":
            item.update(
                lastContentAt=at,
                location=location or None,
                lastReportId=event.payload.get("report_id"),
            )
        writes.append(self.repo.put(f"CASE#{case_id}", **item))
        writes.extend(related)
        return self._apply(case_id, writes)

    def transition(
        self,
        case: Case,
        event: EventEnvelope,
        target: str | None = None,
        *,
        reason: str | None = None,
        outcome: Outcome | None = None,
        stock_mismatch: bool = False,
        survivor: Case | None = None,
        volunteer_id: str | None = None,
        location: dict | None = None,
        related: tuple[dict, ...] = (),
        note: str | None = None,
    ) -> Case:
        """Omit target for a timeline-only event. Pass the snapshot used to decide."""
        if self.repo.read(case.case_id, f"EVENT_ID#{event.event_id}"):
            return self.repo.get(case.case_id)
        if case.mode != event.mode:
            raise ValueError("case mode mismatch")
        actor = event.actor.type
        if target is not None and not can_transition(case.state, target, actor):
            raise ValueError("illegal transition")
        now = self.repo.clock.now()
        at = stamp(now)
        changes = {"state": target or case.state, "updatedAt": at}
        if event.type == "case.content_added":
            changes.update(lastContentAt=at, lastReportId=event.payload.get("report_id"))
            if location:
                changes.update(location=location)
            if case.awaiting == ("LOCATION" if location else "CONTENT"):
                changes.update(awaiting=None)
        guard, params = "", {}
        writes = []
        if target and (case.state in ("ASSIGNED", "ON_SITE") or target == "ASSIGNED"):
            if not related:
                raise ValueError("assignment transaction required")
            if target != "ASSIGNED":
                guard = " AND activeAssignment = :epoch AND assignedVolunteerId = :vol"
                vol = event.actor.ref if actor == "volunteer" else case.assigned_volunteer_id
                params = {":epoch": case.dispatch_epoch, ":vol": vol}
                if target != "ON_SITE":
                    changes.update(activeAssignment=None, assignedVolunteerId=None)
        if case.state == "NEW" and target:
            if case.awaiting == "LOCATION" and target in ("DISPATCHING", "NEEDS_INFO"):
                raise ValueError("location required")
            changes.update(awaiting=None)
        if target in ("RESOLVED", "MERGED", "CANCELLED"):
            changes.update(closedAt=at, GSI1PK=None, GSI1SK=None)
        if target == "CANCELLED":
            if actor == "reporter":
                reason = "REPORTER_CANCELLED"
                guard += " AND createdAt > :cut"
                params[":cut"] = stamp(now - timedelta(minutes=10))
            elif reason not in ("COORDINATOR_CLOSED", "FALSE_REPORT"):
                raise ValueError("cancel reason required")
            changes.update(cancelReason=reason)
        elif target == "MERGED":
            if (
                not survivor
                or survivor.case_id == case.case_id
                or survivor.state not in OPEN
                or survivor.mode != case.mode
            ):
                raise ValueError("distinct open survivor required")
            guard = " AND attribute_not_exists(activeAssignment)"
            changes.update(mergedInto=survivor.case_id)
            writes = self._event(survivor, event, at, survivor.state, fromState=survivor.state)
            count = survivor.reporter_count + case.reporter_count
            patch = {"state": survivor.state, "reporterCount": count, "updatedAt": at}
            writes.append(self.repo.update(survivor, patch))
        elif target == "RESOLVED":
            if (
                not outcome
                or not outcome.codes
                or (outcome.case_id, outcome.dispatch_epoch, outcome.volunteer_id)
                != (case.case_id, case.dispatch_epoch, case.assigned_volunteer_id)
            ):
                raise ValueError("matching outcome required")
            changes.update(outcomes=outcome.codes)
            if stock_mismatch:
                changes.update(flags=sorted({*case.flags, "STOCK_MISMATCH"}))
        elif target == "DISPATCHING":
            if case.state in ("RESOLVED", "ASSIGNED", "ON_SITE"):
                changes.update(dispatchEpoch=case.dispatch_epoch + 1, unassignedSince=at)
                if case.state in ("ASSIGNED", "ON_SITE"):
                    changes.update(
                        round=None, roundUntil=None, escalateAt=None, noVolunteerUntil=None
                    )
            if case.state == "RESOLVED":
                guard = " AND closedAt > :cut"
                params[":cut"] = stamp(now - timedelta(hours=6))
                changes.update(reopenedAt=at, closedAt=None)
                if case.city_id:
                    changes.update(GSI1PK=f"OPEN#{case.city_id}")
        elif target == "ESCALATED":
            changes.update(escalatedAt=at)
            if event.type == "case.escalate":
                changes["alertPending"] = True
        elif target == "ASSIGNED":
            vol = event.actor.ref if actor == "volunteer" else volunteer_id
            if not vol:
                raise ValueError("missing volunteer")
            changes.update(activeAssignment=case.dispatch_epoch, assignedVolunteerId=vol)
            changes.update(unassignedSince=None)
        if case.city_id and target in ("DISPATCHING", "ASSIGNED", "ESCALATED"):
            rank = 0 if target == "ESCALATED" else case.queue_rank
            changes.update(GSI1SK=f"{rank}#{stamp(case.created_at)}")
        writes.append(self.repo.update(case, changes, guard, **params))
        extra = {"note": note} if note else {}
        events = self._event(
            case, event, at, changes["state"], fromState=case.state, reason=reason, **extra
        )
        return self._apply(case.case_id, [*events, *writes, *related])
