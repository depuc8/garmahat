import logging
from unittest.mock import Mock

import pytest

from garmahat.adapters.dynamo import CaseRepository, ConditionFailed
from garmahat.services.conversations import Conversations
from garmahat.testing.clock import FakeClock


@pytest.fixture
def chat(monkeypatch: pytest.MonkeyPatch) -> Conversations:
    repo = CaseRepository(Mock(), "cases", FakeClock())
    meta = {
        "PK": "CASE#c",
        "caseId": "c",
        "mode": "real",
        "createdAt": repo.clock.now(),
        "shortRef": "GM-1111",
        "state": "ON_SITE",
        "activeAssignment": 1,
        "assignedVolunteerId": "v",
        "location": {"point": {"lat": 25, "lng": 85}},
        "needs": [
            {"item": item, "quantity": 2} for item in ("blanket", "shelter_bed", "medical_help")
        ],
        "flags": ["NEEDS_REVIEW"],
    }
    row = {"PK": "CASE#c", "SK": "ASSIGN#1", "volunteerId": "v", "offerId": "c.1.1.v"}
    rows = {
        ("CASE#c", "META"): meta,
        ("CASE#c", "ASSIGN#1"): row,
        ("VOL#v", "META"): {"bag": {"blanket": 3}},
    }
    monkeypatch.setattr(repo, "read_item", lambda pk, sk="META": rows.get((pk, sk), {}))
    service = Conversations(repo, Mock())
    monkeypatch.setattr(service, "_signal", Mock())
    monkeypatch.setattr(service, "_report", Mock())
    return service


def test_delivery_and_double_tap(chat: Conversations, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    repo = chat.repo
    repo.clock.sleep(10)
    chat.record_outcome("v", "c", ["ITEMS_GIVEN"], epoch=1)
    transact = repo.client.transact_write_items
    _, timeline, case, assignment, vol, ledger = transact.call_args.kwargs["TransactItems"]
    assert timeline["Put"]["Item"]["action"] == {"S": "case.resolved"}
    assert case["Update"]["ExpressionAttributeValues"][":old"] == {"S": "ON_SITE"}
    assert "activeAssignment = :epoch" in case["Update"]["ConditionExpression"]
    values = assignment["Update"]["ExpressionAttributeValues"]
    assert values[":at"]["S"] == "2026-12-17T00:00:10.000000Z"
    assert "attribute_not_exists(completedAt)" in assignment["Update"]["ConditionExpression"]
    assert "activeCaseId=:cid" in vol["Update"]["ConditionExpression"]
    assert "bag.#i0>=:q0" in vol["Update"]["ConditionExpression"]
    assert ledger["Put"]["Item"]["qty"] == {"N": "-2"}
    assert ledger["Put"]["Item"]["balanceAfter"] == {"N": "1"}
    repo.read("c").update(state="RESOLVED")
    repo.read("c", "ASSIGN#1").update(completedAt=values[":at"]["S"])
    chat.record_outcome("v", "c", ["ITEMS_GIVEN"], epoch=1)
    transact.assert_called_once()
    assert caplog.text.count("case.resolved") == caplog.text.count("outcome.recorded") == 1


@pytest.mark.parametrize(
    "vid,state,epoch", [("other", "ON_SITE", 1), ("v", "ASSIGNED", 1), ("v", "ON_SITE", 2)]
)
def test_reject_inactive_assignment(chat: Conversations, vid: str, state: str, epoch: int) -> None:
    chat.repo.read("c")["state"] = state
    with pytest.raises(PermissionError):
        chat.record_outcome(vid, "c", ["NOT_FOUND"], epoch=epoch)
    chat.repo.client.transact_write_items.assert_not_called()


def test_short_bag(chat: Conversations, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = chat.repo
    repo.read_item("VOL#v")["bag"]["blanket"] = 1
    commit = Mock(side_effect=[ConditionFailed(4), None])
    monkeypatch.setattr(repo, "commit", commit)
    chat.record_outcome("v", "c", ["ITEMS_GIVEN"])
    first, retry = commit.call_args_list
    assert first.args[4]["Update"]["ExpressionAttributeValues"][":q0"] == {"N": "2"}
    _, _, case, assignment, vol, ledger = retry.args
    flags = case["Update"]["ExpressionAttributeValues"][":flags"]["L"]
    assert flags == [{"S": "NEEDS_REVIEW"}, {"S": "STOCK_MISMATCH"}]
    report = assignment["Update"]["ExpressionAttributeValues"][":outcome"]["M"]
    assert report["items_given"]["L"][0]["M"]["quantity"] == {"N": "2"}
    assert vol["Update"]["ExpressionAttributeValues"][":q0"] == {"N": "1"}
    assert ledger["Put"]["Item"]["qty"] == {"N": "-1"}


def test_shelter_requires_details_and_never_debits_bag(chat: Conversations) -> None:
    with pytest.raises(ValueError):
        chat.record_outcome("v", "c", ["TAKEN_TO_SHELTER"])
    chat.record_outcome("v", "c", ["TAKEN_TO_SHELTER"], shelter_id="s")
    _, _, _, assignment, vol = chat.repo.client.transact_write_items.call_args.kwargs[
        "TransactItems"
    ]
    assert "bag" not in vol["Update"]["UpdateExpression"]
    report = assignment["Update"]["ExpressionAttributeValues"][":outcome"]["M"]
    assert report["shelter"]["M"] == {"shelter_id": {"S": "s"}, "people": {"N": "2"}}
