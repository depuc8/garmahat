"""Persist timers and apply pre-dispatch decisions to the exact case version read."""

import logging
from datetime import timedelta
from typing import Any

from garmahat.adapters.channel import OutboundMessage, PartyRef
from garmahat.adapters.dynamo import CaseRepository
from garmahat.adapters.sim import SimAdapter
from garmahat.config import CityConfig
from garmahat.contracts import InputRefs, Inputs
from garmahat.domain.entities import Case
from garmahat.domain.keywords import scan
from garmahat.services import medical, messenger, parties
from garmahat.services.case import stamp
from garmahat.services.triage import TriageRequest, TriageService


def settings(repo: CaseRepository, case: Case) -> CityConfig:
    pk = f"CITY#{case.city_id}"
    version = repo.read_item(pk)["configVersion"]
    return CityConfig.model_validate(repo.read_item(pk, f"CONFIG#{version}"))


def initialize(repo: CaseRepository, case: Case) -> None:
    config = settings(repo, case)
    timers = config.timers

    def duration(key: str, default: int) -> int:
        return max(1, round(timers.get(key, default) * config.timer_scale))

    def deadline(key: str, default: int) -> str:
        return stamp(case.created_at + timedelta(seconds=duration(key, default)))

    changes = {
        "state": case.state,
        "contentUntil": deadline("contentWaitS", 30),
        "remindAt": deadline("locationReminderS", 120),
        "locationUntil": deadline("locationWaitS", 1800),
        "offerTtlS": duration("offerTtlS", 240),
        "dispatchLadderS": duration("dispatchLadderS", 720),
        "noVolunteerS": duration("noVolunteerS", 60),
        "maxRounds": timers.get("maxRounds", 3),
        "roundSize": timers.get("roundSize", 3),
    }
    repo.commit(repo.update(case, changes))


def triage(repo: CaseRepository, case: Case, version: int) -> None:
    cid, now = case.case_id, repo.clock.now()
    rows = medical.reports(repo, cid)
    ids = [row["reportId"] for row in rows]
    text = "\n".join(row.get("text", "") for row in rows)
    resp = medical.answer(rows, repo.read(cid).get("respAskedAt"))
    cues = scan(text).facts
    weather = min(
        repo.query(f"CITY#{case.city_id}", "WX#"), key=lambda r: r["apparentC"], default={}
    )
    inputs = Inputs(
        apparent_temperature_c=weather.get("apparentC", 8),
        weather_observed_at=weather.get("observedAt", now),
        weather_source="city_worst_case" if weather else "default",
        minutes_unassigned=max(0, int((now - case.created_at).total_seconds() / 60)),
    )
    request = TriageRequest(
        cid,
        version,
        text,
        parties.language(text, cues.report_language),
        cues.report_script,
        inputs,
        InputRefs(report_ids=ids, weather_snapshot=weather.get("SK")),
        "initial" if version == 1 else "follow_up_answer" if resp else "new_report",
        resp,
    )
    logging.getLogger(__name__).info("AI: stub caseId=%s", cid)
    TriageService(settings(repo, case).items).run(repo, request, expected_version=case.version)


def location_timeout(repo: CaseRepository, table: Any, case: Case, *, final: bool) -> None:
    cid = case.case_id
    if final:
        # §5.1 does not permit system cancellation. Leave incomplete reports for review.
        changes = {
            "state": case.state,
            "incomplete": True,
            "awaiting": None,
            "flags": sorted({*case.flags, "NEEDS_REVIEW"}),
        }
    else:
        for row in repo.query(f"CASE#{cid}", "REPORTER#"):
            if row["channel"] == "sim":
                pid = row["SK"].removeprefix("REPORTER#")
                lang = repo.read_item(f"SIMPHONE#{pid}").get("language", "en")
                msg = OutboundMessage(
                    PartyRef(pid, "reporter", "sim", lang),
                    "reporter.ask_location",
                    f"{cid}:location_reminder:{pid}",
                    case_ref=case.short_ref,
                    interaction="location_request",
                    mode=case.mode,
                )
                messenger.send(msg, table, {"sim": SimAdapter(table)})
        changes = {"state": case.state, "reminded": True}
    repo.commit(repo.update(case, changes))
