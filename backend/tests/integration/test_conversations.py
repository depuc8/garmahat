import json
from typing import Any
from unittest.mock import Mock

import boto3
import pytest

from garmahat.adapters.sim import build_inbound_event
from garmahat.handlers import volunteer, wa_inbound
from garmahat.handlers.workflow import apply
from garmahat.services import dispatch, intake, workflow
from garmahat.services.conversations import Conversations
from garmahat.services.ranking import next_round, rank
from garmahat.services.routing import Route
from tests.integration.conftest import World

pytestmark = pytest.mark.ddb


@pytest.fixture
def chat(world: World, monkeypatch: pytest.MonkeyPatch) -> Any:
    repo = world.svc.repo
    monkeypatch.setenv("AWS_CONFIG_FILE", "/dev/null")
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", "/dev/null")
    table = (
        boto3.Session()
        .resource(
            "dynamodb",
            endpoint_url=world.client.meta.endpoint_url,
            region_name="ap-south-1",
            aws_access_key_id="local",
            aws_secret_access_key="local",
        )
        .Table(world.table)
    )
    monkeypatch.setattr(wa_inbound, "_resources", lambda: (table, b"test", repo))
    signals = []
    monkeypatch.setattr(
        workflow, "request_signal", lambda cid: signals.append(repo.read(cid)["state"])
    )
    cid = world.case(
        round=0,
        location={"point": {"lat": 25, "lng": 85}, "address": "private address"},
        summaryEn="private transcript",
        needs=[{"item": "blanket", "quantity": 1}],
        urgencyLevel="CRITICAL",
        dispatchLadderS=720,
    )
    world.put(PK="CASE#" + cid, SK="REPORTER#riya", channel="sim")
    phones, ids, candidates = {}, {}, []
    for n, pid in enumerate(["riya", "aman", "neha", "priya"], 1):
        role = "reporter" if n == 1 else "volunteer"
        phones[pid] = {"role": role, "language": "en", "number": f"+91 00000 0000{n}"}
        world.put(PK="SIMPHONES", SK="PHONE#" + pid, **phones[pid])
        world.put(PK="SIMPHONE#" + pid, SK="META", **phones[pid])
        if n > 1:
            vid = ids[pid] = world.volunteer(
                pid.title() + " Private",
                party={"id": pid, "channel": "web" if n == 4 else "sim"},
                bag={"blanket": 1},
                lastPosAt=repo.read(cid)["createdAt"],
            )
            candidates.append(
                rank(
                    world.volunteer_item(vid),
                    {"blanket": 1},
                    Route(301, 788, "straight_line_fallback"),
                    next_round(repo.read(cid), dispatch.DEFAULTS),
                    world.clock.now(),
                    0,
                    False,
                )
            )
    monkeypatch.setattr(dispatch, "nearest", lambda *_: candidates)
    for _ in range(2):
        apply(repo, table, {"caseId": cid, "action": "OFFER", "seen": 1, "epoch": 1})

    def send(pid: str, choice: str) -> None:
        record = build_inbound_event(phones[pid], {"kind": "interactive", "interactiveId": choice})
        assert wa_inbound.handler({"Records": [record]}, None) == {"batchItemFailures": []}

    def messages(pid: str) -> list:
        return [json.loads(r["payload"]) for r in repo.query("SIMPHONE#" + pid, "MSG#")]

    def api(pid: str, field: str, **args: Any) -> Any:
        return volunteer.resolve(
            Conversations(repo, table),
            {"identity": {"username": ids[pid]}, "info": {"fieldName": field}, "arguments": args},
        )

    return cid, ids, send, messages, api, signals


def test_buttons_and_arrival(chat: Any, world: World) -> None:
    cid, ids, send, messages, api, signals = chat
    [offer] = messages("aman")
    assert all(word in offer["body"] for word in ("blanket", "788 m", "6 min"))
    accept, skip = [b["id"] for b in offer["buttons"]]
    assert accept == f"O|R|{cid}|1|1|{ids['aman']}|A" and skip == accept[:-1] + "P"
    send("neha", accept)
    for bad in [
        accept.replace("|R|", "|D.demo|"),
        accept + "|A",
        accept.replace("|1|", "|01|"),
        skip + "ASS",
    ]:
        send("aman", bad)
    assert not signals and len(messages("aman")) == 1
    send("aman", accept)
    send("aman", accept)
    assignment = messages("aman")[-1]
    assert "https://www.google.com/maps/dir/?api=1&destination=25.0,85.0" in assignment["body"]
    assert "private" not in str(messages("aman")).lower()
    reached, _, _ = [b["id"] for b in assignment["buttons"]]
    assert reached == f"S|R|{cid}|1|REACHED"
    send("neha", messages("neha")[0]["buttons"][0]["id"])
    assert len(messages("neha")) == 2 and "Someone closer" in messages("neha")[1]["text"]
    send("neha", reached)
    send("aman", reached.replace("|1|", "|2|"))
    assert signals == ["ASSIGNED"]
    send("aman", reached)
    assert api("aman", "markReached", caseId=cid)["state"] == "ON_SITE"
    assert signals == ["ASSIGNED", "ON_SITE"]
    assert world.get("CASE#" + cid, "ASSIGN#1")["reachedAt"]
    assert [e["action"] for e in world.rows(cid, "EVT#")].count("case.reached") == 1
    eta, arrival = messages("riya")
    assert "Aman" in eta["text"] and "6 min" in eta["text"]
    assert "Aman has reached" in arrival["text"] and "Private" not in str(messages("riya"))


def test_pass_and_web_claim(chat: Any, world: World) -> None:
    cid, ids, send, messages, api, signals = chat
    send("aman", messages("aman")[0]["buttons"][1]["id"])
    rows = messages("aman")[1]["rows"]
    assert [r["id"].split("|")[-1] for r in rows] == ["FAR", "STOCK", "BUSY", "OTHER"]
    send("neha", rows[0]["id"])
    send("aman", rows[1]["id"])
    send("aman", rows[2]["id"])
    assert world.get("CASE#" + cid, "OFFER#1#1#" + ids["aman"])["passReason"] == "no_stock"
    [offer] = api("priya", "pendingOffers")
    assert "private" not in str(offer) and offer["etaS"] == 301
    args = {"offerId": offer["offerId"], "accept": True, "clientRequestId": "web"}
    with pytest.raises(PermissionError):
        api("neha", "respondToOffer", **args)
    assert api("priya", "respondToOffer", **args)["outcome"] == "WON"
    assert api("priya", "respondToOffer", **args)["outcome"] == "ALREADY_WON"
    assert api("priya", "activeCase")["caseId"] == cid and not api("priya", "pendingOffers")
    assert api("priya", "markReached", caseId=cid)["state"] == "ON_SITE"
    assert signals == ["DISPATCHING", "ASSIGNED", "ON_SITE"]
    assert not messages("priya") and "Priya" in messages("riya")[0]["text"]


def test_release(chat: Any, world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    cid, ids, send, messages, _, _ = chat
    start = Mock()
    monkeypatch.setattr(intake, "start_epoch", start)
    send("aman", messages("aman")[0]["buttons"][0]["id"])
    send("aman", messages("aman")[1]["buttons"][2]["id"])
    start.assert_called_once_with(cid, 2)
    assert world.volunteer_item(ids["aman"])["activeCount"] == 0
    assert world.get("CASE#" + cid)["state"] == "DISPATCHING"


def test_web_pass_and_expiry(chat: Any, world: World) -> None:
    cid, ids, send, messages, api, signals = chat
    [offer] = api("priya", "pendingOffers")
    reply = api(
        "priya",
        "respondToOffer",
        offerId=offer["offerId"],
        accept=False,
        passReason="TOO_FAR",
        clientRequestId="pass",
    )
    assert reply["outcome"] == "PASSED"
    assert world.get("CASE#" + cid, "OFFER#1#1#" + ids["priya"])["passReason"] == "too_far"
    world.clock.advance(121)
    send("neha", messages("neha")[0]["buttons"][0]["id"])
    assert "no longer open" in messages("neha")[1]["text"]
    assert signals == ["DISPATCHING"]
