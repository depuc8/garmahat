from typing import Any

import pytest
from botocore.exceptions import ClientError

from garmahat.adapters.dynamo import CaseRepository
from garmahat.domain.case_transitions import OPEN
from garmahat.domain.seed_values import SEED_BAG
from garmahat.services.case import stamp
from garmahat.services.ops_reset import OpsReset
from tests.integration.conftest import World

pytestmark = pytest.mark.ddb


def rows(repo: CaseRepository, pk: str, prefix: str) -> list[dict]:
    return list(repo.query(pk, prefix))


class FakeStates:
    """Step Functions double: two running executions per case, one unrelated."""

    def __init__(self, names: list[str]) -> None:
        self.running = {f"arn:exec:{n}": n for n in names}
        self.stopped: list[str] = []
        self.exceptions = type("E", (), {"ExecutionDoesNotExist": ClientError})

    def get_paginator(self, name: str) -> Any:
        assert name == "list_executions"
        outer = self

        class Pages:
            def paginate(self, **kwargs: Any) -> list[dict]:
                assert kwargs["statusFilter"] == "RUNNING"
                return [
                    {
                        "executions": [
                            {"name": n, "executionArn": a} for a, n in outer.running.items()
                        ]
                    }
                ]

        return Pages()

    def stop_execution(self, executionArn: str, cause: str) -> None:
        self.stopped.append(executionArn)
        self.running.pop(executionArn)


def test_reset_closes_cases_frees_volunteer_refills_bag_and_is_idempotent(world: World) -> None:
    repo: CaseRepository = world.svc.repo
    now = stamp(world.clock.now())
    cases = {s: world.case(s) for s in OPEN}
    resolved = world.case("RESOLVED", GSI1PK=None)
    aman = world.volunteer("Aman Test", bag=SEED_BAG | {"blanket": 1, "food": 3}, activeCount=1)
    kabir = world.volunteer("Kabir Test", bag=SEED_BAG | {"hot_meal": 0}, activeCount=1)
    cid = cases["ASSIGNED"]
    for case_id, vid in ((cid, aman), (cases["ON_SITE"], kabir)):
        world.put(PK=f"CASE#{case_id}", SK="ASSIGN#1", volunteerId=vid, claimedAt=now)
        for pk, change, values in (
            (
                f"CASE#{case_id}",
                "activeAssignment = :e, assignedVolunteerId = :v",
                {":e": {"N": "1"}, ":v": {"S": vid}},
            ),
            (f"VOL#{vid}", "activeCaseId = :c", {":c": {"S": case_id}}),
        ):
            world.client.update_item(
                TableName=world.table,
                Key={"PK": {"S": pk}, "SK": {"S": "META"}},
                UpdateExpression="SET " + change,
                ExpressionAttributeValues=values,
            )
    neha = world.volunteer("Neha Test", bag=dict(SEED_BAG))
    world.offer(cases["DISPATCHING"], neha)
    world.offer(cases["ESCALATED"], neha, state="PASSED")
    world.put(PK="SHELTER#s1", SK="META", id="s1", capacity=12, freeBeds=3)
    world.put(
        PK="SHELTER#s2",
        SK="META",
        id="s2",
        capacity=8,
        freeBeds=8,
        bedsUpdatedAt="2026-12-15T00:00:00.000000Z",
    )
    world.put(PK="SIMPHONES", SK="PHONE#riya", label="Riya")
    world.put(PK="SIMPHONES", SK="PHONE#aman", label="Aman", language="hi-Latn")
    for n in range(30):
        world.put(PK="SIMPHONE#riya", SK=f"MSG#{n:03}", payload="x")
    world.put(PK="SIMPHONE#aman", SK="MSG#000", payload="x")
    world.put(PK="SIMPHONE#aman", SK="META", role="volunteer", language="en")
    states = FakeStates([f"{cid}-1" for cid in cases.values()] + [f"{resolved}-1", "other-1"])

    summary = OpsReset(repo, states, "arn:machine").run()

    assert summary == {
        "casesClosed": 6,
        "offersWithdrawn": 1,
        "volunteersFreed": 2,
        "bagsRefilled": 2,
        "bedsReset": 1,
        "simMessagesDeleted": 31,
        "executionsStopped": 6,
    }
    for state, case_id in cases.items():
        case = world.get(f"CASE#{case_id}")
        assert case["state"] == "CANCELLED", state
        assert case["cancelReason"] == "COORDINATOR_CLOSED"
        assert "GSI1PK" not in case and "GSI1SK" not in case
        events = [r for r in world.rows(case_id, "EVT#") if r["action"] == "ops.walkthrough_reset"]
        assert len(events) == 1 and events[0]["note"] == "WALKTHROUGH_RESET"
    untouched = world.get(f"CASE#{resolved}")
    assert untouched["state"] == "RESOLVED" and untouched["version"] == 1
    assert sorted(states.running.values()) == [f"{resolved}-1", "other-1"]
    assert world.state(f"{cases['DISPATCHING']}.1.1.{neha}") == "WITHDRAWN"
    assert world.state(f"{cases['ESCALATED']}.1.1.{neha}") == "PASSED"
    assigned = world.get(f"VOL#{aman}")
    assert assigned["activeCount"] == 0 and "activeCaseId" not in assigned
    assert assigned["bag"] == SEED_BAG
    assert world.get(f"CASE#{cid}", "ASSIGN#1")["releaseReason"] == "WALKTHROUGH_RESET"
    ledger = rows(repo, f"HOLDER#VOL#{aman}", "LEDGER#")
    assert sorted((r["item"], r["qty"], r["balanceAfter"]) for r in ledger) == [
        ("blanket", 3, 4),
        ("food", -3, 0),
    ]
    assert {r["reason"] for r in ledger} == {"WALKTHROUGH_RESET"}
    owed = rows(repo, f"HOLDER#VOL#{kabir}", "LEDGER#")
    assert [(r["item"], r["qty"]) for r in owed] == [("hot_meal", 2)]
    assert world.get(f"VOL#{kabir}")["bag"] == SEED_BAG
    assert world.get("SHELTER#s1")["freeBeds"] == 12
    assert world.get("SHELTER#s2")["freeBeds"] == 8
    assert world.get("SHELTER#s2")["bedsUpdatedAt"] == now
    beds = rows(repo, "SHELTER#s1", "BED#")
    assert len(beds) == 1 and beds[0]["value"] == 12 and beds[0]["kind"] == "absolute"
    assert rows(repo, "SHELTER#s2", "BED#") == []
    assert rows(repo, "SIMPHONE#riya", "MSG#") == []
    assert rows(repo, "SIMPHONE#aman", "MSG#") == []
    assert world.get("SIMPHONE#aman")["role"] == "volunteer"
    assert world.get("SIMPHONE#aman")["language"] == "hi-Latn"

    again = OpsReset(repo, states, "arn:machine").run()
    assert again == dict.fromkeys(summary, 0)
    assert len(rows(repo, f"HOLDER#VOL#{aman}", "LEDGER#")) == len(ledger)
