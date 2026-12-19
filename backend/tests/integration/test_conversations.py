import json
from typing import Any
from unittest.mock import Mock

import boto3
import pytest

from garmahat.adapters.dynamo import ConditionFailed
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


def test_outcome_list_and_taps(chat: Any, world: World) -> None:
    cid, ids, send, messages, api, signals = chat
    send("aman", messages("aman")[0]["buttons"][0]["id"])
    reached = messages("aman")[1]["buttons"][0]["id"]
    send("aman", reached)
    [menu] = [m for m in messages("aman") if "rows" in m]
    delivery = menu["rows"][0]["id"]
    assert delivery == f"U|R|{cid}|1|ITEMS_GIVEN"
    send("neha", delivery)
    for bad in ("D.demo|" + cid + "|1", cid + "|01", cid + "|2", cid + "|१", "é|1"):
        send("aman", f"U|{bad}|ITEMS_GIVEN")
    send("aman", f"U|R|{cid}|1|BOGUS")
    assert signals == ["ASSIGNED", "ON_SITE"]
    send("aman", delivery)
    send("aman", delivery)
    send("aman", f"U|R|{cid}|1|NOT_FOUND")
    assert api("aman", "activeCase") is None
    assert signals == ["ASSIGNED", "ON_SITE", "RESOLVED"]
    assert len(messages("riya")) == 3 and "closed" in messages("riya")[-1]["text"]
    thanks = [m for m in messages("aman") if "next request" in (m.get("text") or "")]
    assert len(thanks) == 1
    vol = world.volunteer_item(ids["aman"])
    assert vol["bag"] == {"blanket": 0} and vol["activeCount"] == 0
    assert "activeCaseId" not in vol
    repo = world.svc.repo
    meta = repo.read(cid)
    assert meta["closedAt"] and meta["outcomes"] == ["ITEMS_GIVEN"]
    assert not {"GSI1PK", "GSI1SK", "activeAssignment"} & meta.keys()
    assert repo.read(cid, "ASSIGN#1")["outcome"]["source"] == "whatsapp"
    [entry] = repo.query("HOLDER#VOL#" + ids["aman"], "LEDGER#")
    assert (entry["reason"], entry["qty"], entry["balanceAfter"]) == ("DELIVERY", -1, 0)
    assert workflow.decision(repo, {"caseId": cid, "epoch": 1})["action"] == "DONE"


def test_web_outcome_short_bag_is_atomic(
    chat: Any, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    cid, ids, _, messages, api, signals = chat
    [offer] = api("priya", "pendingOffers")
    api("priya", "respondToOffer", offerId=offer["offerId"], accept=True, clientRequestId="web")
    api("priya", "markReached", caseId=cid)
    repo, vid = world.svc.repo, ids["priya"]
    before = repo.read(cid)
    commit = repo.commit
    cancelled = []
    holder = f"HOLDER#VOL#{vid}"

    def observe(*writes: dict) -> None:
        try:
            commit(*writes)
        except ConditionFailed as exc:
            cancelled.append(exc.args[0])
            assert repo.read(cid) == before
            assert "completedAt" not in repo.read(cid, "ASSIGN#1")
            assert world.volunteer_item(vid)["activeCaseId"] == cid
            assert world.volunteer_item(vid)["bag"] == {"blanket": 1}
            assert not list(repo.query(holder, "LEDGER#"))
            assert not any(e["action"] == "case.resolved" for e in world.rows(cid, "EVT#"))
            raise

    monkeypatch.setattr(repo, "commit", observe)
    items = [{"item": "blanket", "quantity": 3}, {"item": "socks", "quantity": 1}]
    args = {"caseId": cid, "codes": ["ITEMS_GIVEN"], "itemsGiven": items, "note": "test"}
    with pytest.raises(PermissionError):
        api("aman", "recordOutcome", **args)
    for _ in range(2):
        assert api("priya", "recordOutcome", **args)["state"] == "RESOLVED"
    assert len(cancelled) == 1
    after = repo.read(cid)
    assert "STOCK_MISMATCH" in after["flags"] and after["eventSeq"] == before["eventSeq"] + 1
    row = repo.read(cid, "ASSIGN#1")
    assert row["completedAt"] and row["outcome"]["items_given"] == items
    assert row["outcome"]["source"] == "web" and row["outcome"]["note"] == "test"
    assert world.volunteer_item(vid)["bag"] == {"blanket": 0}
    assert world.volunteer_item(vid)["activeCount"] == 0
    assert sorted((r["item"], r["qty"]) for r in repo.query(holder, "LEDGER#")) == [
        ("blanket", -1),
        ("socks", 0),
    ]
    assert signals.count("RESOLVED") == 1 and len(messages("riya")) == 3


def test_shelter_tap_needs_details_before_closing(chat: Any, world: World) -> None:
    cid, ids, send, messages, api, signals = chat
    repo = world.svc.repo
    world.put(**dict(repo.read(cid), triageVersion=1))
    world.put(PK=f"CASE#{cid}", SK="TRIAGE#1", record={"output": {"people_count": 2}})
    send("aman", messages("aman")[0]["buttons"][0]["id"])
    send("aman", messages("aman")[1]["buttons"][0]["id"])
    send("aman", f"U|R|{cid}|1|TAKEN_TO_SHELTER")
    assert "still open" in messages("aman")[-1]["text"]
    assert signals == ["ASSIGNED", "ON_SITE"]
    result = api("aman", "recordOutcome", caseId=cid, codes=["TAKEN_TO_SHELTER"], shelterId="s")
    assert result["state"] == "RESOLVED"
    assert world.volunteer_item(ids["aman"])["bag"] == {"blanket": 1}
    assert repo.read(cid, "ASSIGN#1")["outcome"]["shelter"] == {"shelter_id": "s", "people": 2}


def test_missing_bag_records_zero_delivery(chat: Any, world: World) -> None:
    cid, ids, send, messages, _, _ = chat
    vid = ids["aman"]
    send("aman", messages("aman")[0]["buttons"][0]["id"])
    send("aman", messages("aman")[1]["buttons"][0]["id"])
    vol = world.volunteer_item(vid)
    del vol["bag"]
    world.put(**vol)
    send("aman", f"U|R|{cid}|1|ITEMS_GIVEN")
    assert "STOCK_MISMATCH" in world.svc.repo.read(cid)["flags"]
    [entry] = world.svc.repo.query(f"HOLDER#VOL#{vid}", "LEDGER#")
    assert entry["qty"] == entry["balanceAfter"] == 0


@pytest.fixture
def caretaker_phone(chat: Any, world: World) -> Any:
    from ulid import ULID

    phone = {"number": "+91 00000 00005", "role": "shelter", "entityId": "s", "language": "hi-Deva"}
    world.put(PK="SIMPHONES", SK="PHONE#caretaker", **phone)
    world.put(PK="SIMPHONE#caretaker", SK="META", **phone)
    world.put(
        PK="SHELTER#s",
        SK="META",
        id="s",
        capacity=12,
        freeBeds=8,
        name="Women Shelter",
        location={"lat": 25, "lng": 85},
        caretakerId="caretaker",
        caretakerParty={"channel": "sim", "id": "caretaker"},
    )

    def inbound(offset: int, **payload: Any) -> None:
        uid = ULID.from_timestamp(world.clock.now().timestamp() + offset)
        record = build_inbound_event(phone, payload, uid=uid)
        assert wa_inbound.handler({"Records": [record]}, None) == {"batchItemFailures": []}

    return inbound


def test_bed_prompt_and_counts(chat: Any, caretaker_phone: Any, world: World) -> None:
    repo = world.svc.repo
    messages = chat[3]
    table, _, _ = wa_inbound._resources()
    event = {
        "identity": {"username": "staff1", "groups": ["coordinator"]},
        "info": {"fieldName": "promptBeds"},
        "arguments": {"shelterId": "s"},
        "requestId": "p1",
    }
    with pytest.raises(PermissionError):
        volunteer.resolve(
            Conversations(repo, table),
            dict(event, identity={"username": "v", "groups": ["volunteer"]}),
        )
    for _ in range(2):
        assert volunteer.resolve(Conversations(repo, table), event)
    [prompt] = messages("caretaker")
    assert "Women Shelter" in prompt["text"]
    assert repo.read_item("SHELTER#s", "PROMPT#p1")["actorId"] == "staff1"
    caretaker_phone(52320, kind="text", text="aaj saat bed khaali hain")
    assert messages("caretaker")[-1]["text"] == "Theek hai: 7 bed khaali (8:02 PM). Dhanyavaad!"
    assert world.get("SHELTER#s")["freeBeds"] == 7
    caretaker_phone(52321, kind="text", text="full")
    assert world.get("SHELTER#s")["freeBeds"] == 0
    caretaker_phone(52319, kind="text", text="6")
    caretaker_phone(52322, kind="text", text="13")
    assert messages("caretaker")[-1]["text"] == "Capacity is 12; please check the number."
    caretaker_phone(52323, kind="text", text="maybe")
    assert "just the number" in messages("caretaker")[-1]["text"]
    world.put(**dict(world.get("SIMPHONE#caretaker"), role="other"))
    caretaker_phone(52324, kind="text", text="5")
    assert world.get("SHELTER#s")["freeBeds"] == 0
    assert [r["value"] for r in repo.query("SHELTER#s", "BED#")] == [7, 0]


def test_voice_beds(
    chat: Any, caretaker_phone: Any, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    from io import BytesIO

    from garmahat.handlers import media_processor

    launched = Mock()
    monkeypatch.setattr(intake, "start_epoch", launched)
    caretaker_phone(52320, kind="audio", mediaKey="sim-media/voice", mimeType="audio/ogg")
    cid, epoch = launched.call_args.args
    table, _, repo = wa_inbound._resources()
    task = workflow.decision(repo, {"caseId": cid, "epoch": epoch})
    assert task["action"] == "TRANSCRIBE"
    s3 = Mock()
    data = {"results": {"items": [], "transcripts": [{"transcript": "aaj saat bed khaali hain"}]}}
    s3.get_object.return_value = {"Body": BytesIO(json.dumps(data).encode())}
    monkeypatch.setattr(media_processor, "repository", lambda: repo)
    monkeypatch.setattr(boto3, "resource", lambda _: Mock(Table=lambda _: table))
    monkeypatch.setattr(boto3, "client", lambda _: s3)
    monkeypatch.setenv("MEDIA_BUCKET", "fake")
    media_processor.handler(dict(task, operation="collect", completed=True), None)
    assert workflow.decision(repo, task)["action"] == "DONE"
    site = world.get("SHELTER#s")
    assert site["bedsSource"] == "voice" and site["freeBeds"] == 7
    assert "8:02 PM" in chat[3]("caretaker")[-1]["text"]


@pytest.mark.parametrize(("choice", "beds", "remaining"), [(0, 8, 6), (1, 8, 8), (0, 1, 0)])
def test_caretaker_arrival(
    chat: Any,
    caretaker_phone: Any,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    choice: int,
    beds: int,
    remaining: int,
) -> None:
    cid, ids, send, messages, _, _ = chat
    sns = Mock()
    sns.publish.return_value = {"MessageId": "published"}
    monkeypatch.setenv("ALARM_TOPIC", "fake")
    monkeypatch.setattr(boto3, "client", lambda _: sns)
    repo = world.svc.repo
    send("aman", messages("aman")[0]["buttons"][0]["id"])
    send("aman", messages("aman")[1]["buttons"][0]["id"])
    world.put(**dict(repo.read(cid), triageVersion=1))
    world.put(PK=f"CASE#{cid}", SK="TRIAGE#1", record={"output": {"people_count": 2}})
    world.put(**dict(repo.read(cid, "ASSIGN#1"), recommendedShelterId="s"))
    world.put(**dict(world.get("SHELTER#s"), freeBeds=beds))
    send("aman", f"U|R|{cid}|1|TAKEN_TO_SHELTER")
    assert world.volunteer_item(ids["aman"])["escortCaseId"] == cid
    [notice] = messages("caretaker")
    button = notice["buttons"][choice]["id"]
    assert button.startswith(f"H|R|s|{cid}|")
    for i in range(2):
        caretaker_phone(i, kind="interactive", interactiveId=button, contextMessageId=str(i))
    assert world.get("SHELTER#s")["freeBeds"] == remaining
    assert world.volunteer_item(ids["aman"])["activeCount"] == 0
    assert repo.read(cid, "ARRIVAL#s")["state"] == ("NOSPACE" if choice else "ARRIVED")
    assert len(list(repo.query("SHELTER#s", "BED#"))) == 1 - choice
    assert sns.publish.call_count == int(choice == 1 or beds < 2)
    if sns.publish.called:
        assert json.loads(sns.publish.call_args.kwargs["Message"]) == {
            "caseId": cid,
            "caseRef": repo.read(cid)["shortRef"],
            "kind": "NOSPACE",
        }
