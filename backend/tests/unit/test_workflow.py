from datetime import timedelta

from garmahat.services.case import stamp
from garmahat.services.workflow import decide
from garmahat.testing.clock import FakeClock

EVENT = {"caseId": "c", "epoch": 1}


def snapshot(clock: FakeClock) -> dict:
    def after(seconds: int) -> str:
        return stamp(clock.now() + timedelta(seconds=seconds))

    return {
        "state": "NEW",
        "dispatchEpoch": 1,
        "eventSeq": 7,
        "location": {"point": {}},
        "contentUntil": after(30),
        "remindAt": after(120),
        "locationUntil": after(1800),
        "maxRounds": 3,
        "escalateAt": after(720),
    }


def test_content_and_location() -> None:
    clock = FakeClock()
    case = snapshot(clock)
    bare = {k: case[k] for k in ("state", "dispatchEpoch", "eventSeq")}
    assert decide(bare, clock.now(), EVENT)["action"] == "INITIALIZE"

    def step(**changes: object) -> dict:
        return decide(case | changes, clock.now(), EVENT)

    assert step()["action"] == "TRIAGE"
    case["awaiting"] = "CONTENT"
    assert step() == dict(
        EVENT, seen=7, action="WAIT", kind="CONTENT", deadline=case["contentUntil"], seconds=30
    )
    clock.advance(25)
    assert step(eventSeq=8)["seconds"] == 5
    assert step(awaiting=None)["action"] == "TRIAGE"
    clock.advance(5)
    assert step()["action"] == "TRIAGE"
    case.update(triageVersion=1, awaiting="LOCATION", location=None)
    assert step()["seconds"] == 90
    assert step(lastReportId="r2")["action"] == "TRIAGE"
    clock.advance(90)
    assert step()["action"] == "REMIND"
    assert step(reminded=True)["seconds"] == 1680
    clock.advance(1680)
    assert step()["action"] == "GIVE_UP"
    assert step(incomplete=True)["action"] == "DONE"
    assert step(location={"point": {}})["action"] == "DISPATCH"


def test_dispatch_and_stale_executions() -> None:
    clock = FakeClock()
    case = dict(snapshot(clock), state="DISPATCHING", triageVersion=1)

    def step(**changes: object) -> dict:
        return decide(case | changes, clock.now(), EVENT)

    for state in ("ASSIGNED", "CANCELLED", "MERGED", "RESOLVED", "ON_SITE"):
        assert step(state=state)["action"] == "DONE"
    assert step(dispatchEpoch=2)["action"] == "DONE"
    assert step()["action"] == "OFFER"
    assert step(round=3)["action"] == "ESCALATE"
    retry = stamp(clock.now() + timedelta(seconds=60))
    assert step(noVolunteerUntil=retry)["action"] == "ESCALATE"
    assert step(state="ESCALATED", alertPending=True)["action"] == "ALERT"
    assert step(state="ESCALATED", noVolunteerUntil=retry)["kind"] == "NO_VOLUNTEER"
    clock.advance(60)
    assert step(state="ESCALATED", noVolunteerUntil=retry)["action"] == "OFFER"
    case.update(roundUntil=case["locationUntil"], pending=True, round=3)
    assert step()["seconds"] == 660
    assert step(lastReportId="r2")["action"] == "TRIAGE"
    assert step(pending=False)["action"] == "FINISH_ROUND"
    clock.advance(660)
    assert step()["action"] == "ESCALATE"
    assert step(state="ESCALATED")["seconds"] == 1080
    clock.advance(1080)
    assert step()["action"] == "FINISH_ROUND"
