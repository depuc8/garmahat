"""Structured extraction. Only explicit Bedrock configuration loads the SDK."""

import asyncio
import json
import logging
import os
from dataclasses import dataclass
from time import monotonic
from typing import Literal, Protocol

from pydantic import BaseModel

from .stub import stub_triage


@dataclass(frozen=True)
class LlmResult:
    output: BaseModel
    raw: str
    model_id: str | None
    latency_ms: int
    input_tokens: int
    output_tokens: int
    engine: Literal["stub", "agent", "keyword"]


class LlmClient(Protocol):
    def extract(
        self, task: str, system: str, content: dict, output_model: type[BaseModel], timeout_s: float
    ) -> LlmResult: ...


class StubLlmClient:
    def extract(
        self, task: str, system: str, content: dict, output_model: type[BaseModel], timeout_s: float
    ) -> LlmResult:
        if task == "bed_parser":
            out = output_model.model_validate(
                {"free_beds": None, "confidence": 0, "interpretation": "AI: stub"}
            )
        elif task == "triage":
            out = output_model.model_validate(stub_triage(**content))
        else:
            raise ValueError("unsupported stub task")
        return LlmResult(out, out.model_dump_json(), "stub-llm/1.0", 0, 0, 0, "stub")


class StrandsBedrockClient:
    def __init__(self, models: dict[str, str]) -> None:
        self.models = models

    def extract(
        self, task: str, system: str, content: dict, output_model: type[BaseModel], timeout_s: float
    ) -> LlmResult:
        os.environ["STRANDS_OTEL_DISABLED"] = "true"
        logging.getLogger("strands").setLevel(logging.CRITICAL + 1)
        from botocore.config import Config
        from strands import Agent
        from strands.agent import AgentResult
        from strands.models import BedrockModel

        model_id = self.models[task]
        start = monotonic()
        model = BedrockModel(
            model_id=model_id,
            region_name="ap-south-1",
            temperature=0,
            max_tokens=700,
            boto_client_config=Config(
                connect_timeout=timeout_s, read_timeout=timeout_s, retries={"total_max_attempts": 1}
            ),
        )
        # Strands 1.70 otherwise negotiates native output with the provider.
        model._supports_structured_output = False
        agent = Agent(model=model, system_prompt=system, callback_handler=None, retry_strategy=None)
        data = json.dumps(content, ensure_ascii=False).replace("<", r"\u003c")

        async def invoke() -> AgentResult:
            async with asyncio.timeout(timeout_s):
                return await agent.invoke_async(
                    f"<report>{data}</report>", structured_output_model=output_model
                )

        result = asyncio.run(invoke())
        out = output_model.model_validate(result.structured_output)
        usage = result.metrics.accumulated_usage
        return LlmResult(
            out,
            out.model_dump_json(),
            model_id,
            round((monotonic() - start) * 1000),
            usage["inputTokens"],
            usage["outputTokens"],
            "agent",
        )


def from_config(config: dict) -> LlmClient:
    """Read llm.client and task IDs from llm.models (triage, bed_parser, dup_judge)."""
    llm = config.get("llm", {})
    match llm.get("client", "stub"):
        case "stub":
            return StubLlmClient()
        case "bedrock":
            return StrandsBedrockClient(llm["models"])
        case _:
            raise ValueError("unknown llm.client")
