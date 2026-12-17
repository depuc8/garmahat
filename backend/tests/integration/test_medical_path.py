"""S7 end to end: decide() and the workflow handler against DynamoDB Local, with the sim channel."""

import json
import logging
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import boto3
import pytest

# The fixtures and helpers are shared with the channel delivery tests.
import test_channel_delivery as channel
from botocore.client import BaseClient
from test_channel_delivery import PHONE, PIN, inbound, items, receive

from garmahat.adapters.dynamo import CaseRepository, ConditionFailed
from garmahat.config import Configuration
from garmahat.handlers import workflow as handler
from garmahat.llm import StubLlmClient
from garmahat.services import medical, messenger
from garmahat.services.triage import TriageService
from garmahat.services.workflow import decision
from garmahat.services.workflow_intake import initialize
from garmahat.testing.clock import FakeClock

pytestmark = pytest.mark.ddb
table, clock = channel.table, channel.clock  # pytest registers the fixtures by these names
STRONG = {"kind": "text", "text": "woh hil nahi rahe, saans dheemi hai"}
WEAK = {"kind": "text", "text": "saans le rahe hain, bahut thand hai"}
CATALOGUE = messenger.CATALOGUE


class World:
    def __init__(self, table: Any, ddb: BaseClient, clock: FakeClock) -> None:
        self.table, self.clock = table, clock
        self.repo = CaseRepository(ddb, table.name, clock)
        path = Path(__file__).resolve().parents[3] / "tools/seed/data/patna-config.json"
        config = Configuration.from_file(path).config
        config.timer_scale = Decimal("0.1")
        self.repo.commit(
            self.repo.put("CITY#patna", configVersion=1),
            self.repo.put("CITY#patna", "CONFIG#1", **config.model_dump(by_alias=True)),
        )
        self.sns = Mock()
        self.sns.publish.return_value = {"MessageId": "m"}

    @property
    def cid(self) -> str:
        return items(self.table, "CASE#", "META")[0]["caseId"]

    def meta(self) -> dict:
        return self.repo.read(self.cid)

    def step(self) -> str:
        """One decider call and, unless it is a wait, one guarded action."""
        event = {"caseId": self.cid, "epoch": 1}
        result = decision(self.repo, event)
        if result["action"] not in ("WAIT", "DONE"):
            handler.apply(self.repo, self.table, dict(event, **result))
        return result["action"]

    def sent(self, key: str) -> list[dict]:
        texts = {v for k, v in CATALOGUE[key].items() if k in ("en", "hi-Latn", "hi-Deva")}
        rows = items(self.table, PHONE["PK"], "MSG#")
        out = [r for r in rows if r["direction"] == "out"]
        return [
            r
            for r in out
            if json.loads(r["payload"]).get("text", json.loads(r["payload"]).get("body")) in texts
        ]

    def alerts(self) -> list[dict]:
        return [json.loads(c.kwargs["Message"]) for c in self.sns.publish.call_args_list]


@pytest.fixture
def world(table: Any, ddb: BaseClient, clock: FakeClock, monkeypatch: pytest.MonkeyPatch) -> World:
    world = World(table, ddb, clock)
    monkeypatch.setattr(boto3, "client", lambda name: world.sns)
    monkeypatch.setenv("ALARM_TOPIC", "arn:aws:sns:ap-south-1:000000000000:alarms")
    return world


def test_strong_cue_advises_and_alerts_before_the_model(
    world: World, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    receive(inbound(PIN), inbound(STRONG))
    initialize(world.repo, world.repo.get(world.cid))
    calls = []
    original = TriageService.extract

    def extract(self: TriageService, content: dict) -> Any:
        # The advice and the alert are already out when the model is called.
        calls.append((len(world.sent("reporter.emergency_advice")), len(world.alerts())))
        return original(self, content)

    monkeypatch.setattr(TriageService, "extract", extract)
    assert world.step() == "TRIAGE"
    assert calls == [(1, 1)]
    assert world.alerts() == [
        {"caseId": world.cid, "caseRef": world.meta()["shortRef"], "kind": "MEDICAL"}
    ]
    meta = world.meta()
    assert (meta["urgencyLevel"], meta["medicalFlag"]) == ("CRITICAL", True)
    record = world.repo.read(world.cid, "TRIAGE#1")["record"]
    assert record["score_breakdown"]["level"] == "CRITICAL"
    assert {"unresponsive", "breathing_difficulty"} <= set(record["output"]["medical_red_flags"])
    assert record["output"]["missing_info"] == []
    # No follow-up question and no wait: the next step is dispatch.
    assert world.sent("reporter.followup.RESP") == []
    assert world.step() == "DISPATCH"
    assert f"triage.red_flag caseId={world.cid}" in caplog.text
    assert "hil nahi" not in caplog.text and PHONE["number"] not in caplog.text
    # The reviewed wording goes out unchanged, in the reporter's language.
    [advice] = world.sent("reporter.emergency_advice")
    assert (
        json.loads(advice["payload"])["text"] == CATALOGUE["reporter.emergency_advice"]["hi-Latn"]
    )


def test_advice_and_alert_are_idempotent(world: World) -> None:
    receive(inbound(PIN), inbound(STRONG))
    initialize(world.repo, world.repo.get(world.cid))
    case, meta = world.repo.get(world.cid), world.meta()
    medical.advise(world.repo, world.table, case, meta)
    # A redelivered task works from the stale snapshot: every send is deduplicated and the
    # guarded case write is rejected, which the handler treats as "ask the decider again".
    with pytest.raises(ConditionFailed):
        medical.advise(world.repo, world.table, case, meta)
    assert len(world.sent("reporter.emergency_advice")) == 1
    assert len(world.alerts()) == 1
    # A new report re-runs the scan; the advice and the alert are not repeated.
    receive(inbound({"kind": "text", "text": "abhi bhi behosh hain"}))
    assert world.step() == "TRIAGE"
    assert len(world.sent("reporter.emergency_advice")) == 1
    assert len(world.alerts()) == 1
    assert (
        world.repo.read(world.cid, "TRIAGE#1")["record"]["score_breakdown"]["level"] == "CRITICAL"
    )


def test_keyword_flags_survive_a_failing_model(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: Any, **__: Any) -> Any:
        raise TimeoutError

    monkeypatch.setattr(StubLlmClient, "extract", fail)
    receive(inbound(PIN), inbound(STRONG))
    initialize(world.repo, world.repo.get(world.cid))
    assert world.step() == "TRIAGE"
    record = world.repo.read(world.cid, "TRIAGE#1")["record"]
    assert record["engine"] == "keyword_fallback"
    assert record["score_breakdown"]["level"] == "CRITICAL"
    assert len(world.sent("reporter.emergency_advice")) == 1


@pytest.mark.parametrize("reply", ["button", "typed"])
def test_weak_cue_asks_resp_and_no_means_critical(world: World, reply: str) -> None:
    receive(inbound(PIN), inbound(WEAK))
    initialize(world.repo, world.repo.get(world.cid))
    assert world.step() == "TRIAGE"
    # Asked at once, no flag, no advice, no alert; dispatch is not held back.
    [question] = world.sent("reporter.followup.RESP")
    assert question["kind"] == "interactive_buttons"
    assert world.sent("reporter.emergency_advice") == [] and world.alerts() == []
    assert world.repo.read(world.cid, "TRIAGE#1")["record"]["score_breakdown"]["level"] in (
        "HIGH",
        "CRITICAL",
    )
    assert world.meta()["urgencyLevel"] == "HIGH"
    assert world.step() == "DISPATCH"

    world.clock.advance(5)
    if reply == "button":
        tap = f"F|R|{world.cid}|RESP|N"
        receive(inbound({"kind": "interactive", "interactiveId": tap, "interactiveTitle": "Nahi"}))
    else:
        receive(inbound({"kind": "text", "text": "Nahi"}))
    assert world.step() == "TRIAGE"
    record = world.repo.read(world.cid, "TRIAGE#2")["record"]
    assert record["trigger"] == "follow_up_answer"
    assert record["output"]["medical_red_flags"] == ["unresponsive"]
    assert record["score_breakdown"]["level"] == "CRITICAL"
    assert world.meta()["urgencyLevel"] == "CRITICAL"
    assert len(world.sent("reporter.emergency_advice")) == 1
    assert len(world.alerts()) == 1
    assert len(world.sent("reporter.followup.RESP")) == 1  # no second question
    # Dispatch is not held back by a question: the case is already dispatching.
    assert decision(world.repo, {"caseId": world.cid, "epoch": 1})["action"] == "OFFER"


def test_resp_yes_and_traps_do_not_flag(world: World) -> None:
    receive(inbound(PIN), inbound({"kind": "text", "text": "khoon jama dene wali thand hai"}))
    initialize(world.repo, world.repo.get(world.cid))
    assert world.step() == "TRIAGE"
    assert len(world.sent("reporter.followup.RESP")) == 1
    assert world.sent("reporter.emergency_advice") == [] and world.alerts() == []
    assert not world.meta()["medicalFlag"]
    world.clock.advance(5)
    tap = f"F|R|{world.cid}|RESP|Y"
    receive(inbound({"kind": "interactive", "interactiveId": tap, "interactiveTitle": "Haan"}))
    assert world.step() == "TRIAGE"
    assert world.sent("reporter.emergency_advice") == [] and world.alerts() == []
    assert not world.meta()["medicalFlag"]
    assert len(world.sent("reporter.followup.RESP")) == 1


def test_other_buttons_and_stray_ids_are_ignored(world: World) -> None:
    receive(inbound(PIN), inbound(STRONG))
    reports = len(items(world.table, "REPORT#"))
    for tap in ("F|R|x|KIDS|Y", "F|R|x|RESP|", "F|R|x|RESP|YN", "F|R|x"):
        receive(inbound({"kind": "interactive", "interactiveId": tap, "interactiveTitle": "t"}))
    assert len(items(world.table, "REPORT#")) == reports
