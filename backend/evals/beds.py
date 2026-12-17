"""Offline gates for the T03 caretaker set."""

import json
from pathlib import Path

from garmahat.domain.bed_parser import parse_beds, parse_rules
from garmahat.llm import StubLlmClient


def evaluate() -> bool:
    rows = json.loads(Path(__file__).with_name("data").joinpath("bed_parser.json").read_text())
    passed = len(rows) == 40
    for client in (None, StubLlmClient()):
        exact = wrong = 0
        for row in rows:
            text, capacity = row["input"], row["capacity"]
            count = (
                parse_beds(text, capacity, row["last_count"], client)
                if client
                else parse_rules(text, capacity)
            )
            if (count.free_beds if count else None) == row["expected"]["available"]:
                exact += 1
            elif count:
                wrong += 1
        label = "rules + AI: stub" if client else "rules"
        print(
            f"{label} | exact {exact}/{len(rows)} ({exact / len(rows):.1%}) | accepted-but-wrong {wrong}"
        )
        passed &= exact >= 0.9 * len(rows) and wrong == 0
    return passed


if __name__ == "__main__":
    raise SystemExit(0 if evaluate() else 1)
