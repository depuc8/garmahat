import json
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from evals.runner import evaluate
from garmahat.config import Item
from garmahat.contracts import InputRefs, Inputs, TriageOutput
from garmahat.llm import from_config
from garmahat.services.triage import SCHEMA, TriageRequest, TriageService
from garmahat.testing.clock import FakeClock

NOW = FakeClock().now()
WEATHER = Inputs(apparent_temperature_c=19, weather_observed_at=NOW)
REPORT = TriageRequest("c", 1, "behosh", "hi", "latin", WEATHER, InputRefs(report_ids=[]))
CONTENT = {
    "text": "mahila ko topi-moze",
    "language": "hi-Latn",
    "script": "latin",
    "items": {"cap_socks": ["topi-moze"]},
}
ARGS = ("triage", "system", CONTENT, TriageOutput, 8)
ITEMS = {"cap_socks": Item(label="Cap", synonyms=["topi-moze"])}


def test_stub() -> None:
    assert SCHEMA.schema == json.loads(
        (Path(__file__).resolve().parents[3] / "contracts/triage-output.schema.json").read_text()
    )
    client = from_config({})
    result = client.extract(*ARGS)
    assert result == client.extract(*ARGS)
    facts = result.output
    SCHEMA.validate(json.loads(result.raw))
    assert result.model_id == "stub-llm/1.0" and result.engine == "stub"
    assert facts.confidence == 0.6 and facts.rationale.startswith("Stub:")
    assert facts.missing_info == ["responsive", "children_present"]
    assert facts.summary_local != facts.summary_en
    assert facts.needs[0].item == "cap_socks"


@pytest.mark.parametrize("failure", [RuntimeError, TimeoutError])
def test_keyword(failure: type[Exception]) -> None:
    client = Mock()
    client.extract.side_effect = failure("private")
    service = TriageService(ITEMS, client)
    result, errors = service.extract(CONTENT)
    assert result.engine == "keyword" and client.extract.call_count == 2
    assert "private" not in str(errors)
    record = service.assess(REPORT, NOW)
    assert record.engine == "keyword_fallback" and not record.validation.valid
    assert record.score_breakdown.level == "CRITICAL"


@pytest.mark.parametrize(
    "bad", [{"people_count": 2}, {"needs": [{"item": "other", "quantity": 1}]}, {"confidence": 1.5}]
)
def test_retry_and_floor(bad: dict) -> None:
    result = replace(from_config({}).extract(*ARGS), engine="agent")
    result.output.landmark_text = "+91 00000 00001"
    client = Mock()
    client.extract.side_effect = [replace(result, output=result.output.model_dump() | bad), result]
    request = replace(REPORT, text="+91 00000 00001\x00" + " " * 4000 + "behosh")
    record = TriageService(ITEMS, client).assess(request, NOW)
    assert record.engine == "agent_retry" and record.validation.attempts == 2
    assert "Previous attempt" in client.extract.call_args.args[1]
    assert "00000" not in record.model_dump_json() + str(client.extract.call_args)
    assert record.output.medical_red_flags == ["unresponsive"]
    assert record.output.missing_info == [] and record.score_breakdown.level == "CRITICAL"


def test_strands() -> None:
    from strands.models import Model

    model = Mock(spec=Model)
    model.get_config.return_value = {"model_id": "fake"}
    output = from_config({}).extract(*ARGS).output

    async def stream(*args: object, **kwargs: object) -> AsyncIterator[dict]:
        tool = {"name": "TriageOutput", "toolUseId": "fake"}
        yield {"messageStart": {"role": "assistant"}}
        yield {"contentBlockStart": {"start": {"toolUse": tool}, "contentBlockIndex": 0}}
        yield {
            "contentBlockDelta": {
                "delta": {"toolUse": {"input": output.model_dump_json()}},
                "contentBlockIndex": 0,
            }
        }
        yield {"contentBlockStop": {"contentBlockIndex": 0}}
        yield {"messageStop": {"stopReason": "tool_use"}}
        yield {
            "metadata": {
                "usage": {"inputTokens": 4, "outputTokens": 8, "totalTokens": 12},
                "metrics": {"latencyMs": 1},
            }
        }

    model.stream = stream
    client = from_config({"llm": {"client": "bedrock", "models": {"triage": "fake"}}})
    with patch("strands.models.BedrockModel", return_value=model) as factory:
        result = client.extract(*ARGS)
    assert factory.call_args.kwargs["max_tokens"] == 700
    assert result.output == output and result.model_id == "fake"
    assert (result.input_tokens, result.output_tokens) == (4, 8)


def test_baseline(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    assert evaluate("stub", tmp_path)
    output = capsys.readouterr().out
    assert "66 reports" in output and "safety_recall" in output and "needs_f1" in output
    metrics = json.loads(next(tmp_path.rglob("stub.json")).read_text())["metrics"]
    assert len(metrics) == 9 and metrics["first_pass_valid"]["value"] == 1
