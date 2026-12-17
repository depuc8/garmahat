"""Offline-capable extraction and atomic, versioned triage writes."""

import hashlib
import json
import re
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from time import monotonic
from zoneinfo import ZoneInfo

from jsonschema import Draft202012Validator, ValidationError
from pydantic import BaseModel

from garmahat.adapters.dynamo import CaseRepository, ConditionFailed
from garmahat.config import Item
from garmahat.contracts import InputRefs, Inputs, Need, TriageOutput, TriageRecord
from garmahat.domain.entities import Case
from garmahat.domain.keywords import scan
from garmahat.domain.score import score
from garmahat.llm import LlmClient, LlmResult, StubLlmClient
from garmahat.llm.stub import questions
from garmahat.services.case import stamp

ROOT = Path(__file__).resolve().parents[1]
# The Lambda bundle contains only garmahat/. A test checks this snapshot against contracts/.
SCHEMA = Draft202012Validator(json.loads((ROOT / "llm/triage-output.schema.json").read_text()))
PHONE = re.compile(r"\+?(?:\d[ ()-]*){7,}\d")


def clean(text: str) -> str:
    return PHONE.sub("[masked]", re.sub(r"[\x00-\x1f\x7f]", " ", text))


@dataclass(frozen=True)
class TriageRequest:
    case_id: str
    version: int
    text: str = field(repr=False)
    language: str
    script: str
    inputs: Inputs
    refs: InputRefs
    trigger: str = "initial"
    resp: str | None = None  # the reporter's answer to the RESP follow-up, if any


class TriageService:
    def __init__(
        self, items: dict[str, Item], client: LlmClient | None = None, prompt_version: str = "1.0.0"
    ) -> None:
        self.client = client or StubLlmClient()
        self.items = {k: [v.label, *v.synonyms] for k, v in items.items()}
        self.prompt = (ROOT / "agents/prompts/triage" / f"{prompt_version}.md").read_text()
        digest = hashlib.sha256(self.prompt.encode()).hexdigest()[:8]
        self.version = f"triage/{prompt_version}+sha256:{digest}"

    def extract(self, content: dict) -> tuple[LlmResult, list[str]]:
        errors = []
        system = self.prompt
        for _ in range(2):
            try:
                result = self.client.extract("triage", system, content, TriageOutput, 8)
                data = result.output
                if isinstance(data, BaseModel):
                    data = data.model_dump(mode="json")
                SCHEMA.validate(data)
                data = {k: clean(v) if isinstance(v, str) else v for k, v in data.items()}
                facts = TriageOutput.model_validate(data)
                if any(
                    n.item not in self.items and n.item not in {"medical_help", "shelter_bed"}
                    for n in facts.needs
                ):
                    error = "unconfigured item"
                elif facts.report_kind == "person_in_need" and len(facts.people) != min(
                    facts.people_count, 20
                ):
                    error = "people_count inconsistent with people"
                else:
                    return replace(result, output=facts, raw=facts.model_dump_json()), errors
            except ValidationError as exc:
                error = f"schema {exc.validator} at {exc.json_path}"
            except TimeoutError:
                error = "timeout"
            except Exception as exc:  # noqa: BLE001 - SDK failures must fall back
                # Never echo exceptions or validation inputs to the prompt, logs or record.
                error = type(exc).__name__
            errors.append(error)
            system += f"\nPrevious attempt failed ({error}). Return valid structured output."
        fallback = scan(content["text"], language=content["language"]).facts
        fallback.report_script = content["script"]
        fallback.people *= fallback.people_count
        for need in fallback.needs:
            need.quantity = fallback.people_count
        fallback.needs = [
            n for n in fallback.needs if n.item in self.items or n.item == "shelter_bed"
        ]
        return LlmResult(fallback, fallback.model_dump_json(), None, 0, 0, 0, "keyword"), errors

    def assess(self, request: TriageRequest, created_at: datetime) -> TriageRecord:
        start = monotonic()
        text = clean(request.text)
        cues = scan(text, language=request.language, resp=request.resp)
        result, errors = self.extract(
            {
                "text": text[:4000],
                "language": request.language,
                "script": request.script,
                "items": self.items,
                "temperature": request.inputs.apparent_temperature_c,
                "red_flags": cues.facts.medical_red_flags,
                "local_time": created_at.astimezone(ZoneInfo("Asia/Kolkata")).isoformat(),
            }
        )
        fallback = result.engine == "keyword"
        facts = TriageOutput.model_validate(result.output)
        triage = scan(text, facts, resp=request.resp)
        facts = triage.facts
        if facts.medical_red_flags:
            if facts.report_kind == "not_a_report":
                facts.people_count = cues.facts.people_count
                facts.people = cues.facts.people * facts.people_count
            facts.report_kind = "person_in_need"
        impaired = any({"sick", "injured"}.intersection(p.conditions) for p in facts.people)
        if (impaired or facts.medical_red_flags) and not any(
            n.item == "medical_help" for n in facts.needs
        ):
            facts.needs = [*facts.needs[:11], Need(item="medical_help", quantity=1)]
        if fallback or not text.strip():
            triage = replace(triage, review_audio=cues.review_audio, flags=cues.flags)
        breakdown = score(triage, request.inputs)
        facts.missing_info = [] if breakdown.level == "CRITICAL" else questions(facts, text)
        engine = "agent_retry" if errors and result.engine == "agent" else result.engine
        return TriageRecord(
            case_id=request.case_id,
            version=request.version,
            created_at=created_at,
            trigger=request.trigger,
            engine="keyword_fallback" if fallback else engine,
            model_id=result.model_id,
            prompt_version=self.version,
            input_refs=request.refs,
            raw_output=result.raw,
            validation={
                "valid": not fallback,
                "attempts": min(2, len(errors) + 1),
                "errors": errors,
            },
            output=facts,
            score_breakdown=breakdown,
            latency_ms=max(result.latency_ms, round((monotonic() - start) * 1000)),
            tokens={"input": result.input_tokens, "output": result.output_tokens},
            ai_generated_fields=["summary_en", "summary_local", "rationale"],
        )

    def run(
        self, repo: CaseRepository, request: TriageRequest, *, expected_version: int | None = None
    ) -> TriageRecord:
        """Use the same triage version on replay. Supply all content in chronological order."""
        case_id, version = request.case_id, request.version
        sk = f"TRIAGE#{version}"
        meta = repo.read(case_id)
        if existing := repo.read(case_id, sk):
            return TriageRecord.model_validate(existing["record"])
        case = Case.model_validate(meta)
        if expected_version is not None and expected_version != case.version:
            raise ConditionFailed("case changed while gathering reports")
        if version != meta.get("triageVersion", 0) + 1:
            raise ValueError("out of sequence triage")
        record = self.assess(request, repo.clock.now())
        data = json.loads(record.model_dump_json(exclude_unset=True), parse_float=Decimal)
        output, level = record.output, record.score_breakdown.level
        changes = {
            "state": case.state,
            "triageVersion": version,
            "summaryEn": output.summary_en,
            "summaryLocal": output.summary_local,
            "needs": data["output"]["needs"],
            "urgencyLevel": level,
            "medicalFlag": bool(output.medical_red_flags),
            "urgencyScore": record.score_breakdown.score,
            "updatedAt": stamp(record.created_at),
        }
        if expected_version is not None:
            changes["triagedReportId"] = meta.get("lastReportId")
            if case.awaiting == "CONTENT":
                changes["awaiting"] = None
        if not record.validation.valid or output.report_kind == "not_a_report":
            changes["flags"] = sorted({*case.flags, "NEEDS_REVIEW"})
        try:
            repo.commit(repo.put(f"CASE#{case_id}", sk, record=data), repo.update(case, changes))
        except ConditionFailed:
            if existing := repo.read(case_id, sk):
                return TriageRecord.model_validate(existing["record"])
            raise
        return record
