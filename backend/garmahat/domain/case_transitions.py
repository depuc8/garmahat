"""Case edges. The caller supplies triage, timer and dispatch decisions."""

from typing import NamedTuple


class Rule(NamedTuple):
    actors: str
    trigger: str
    guard: str
    effect: str


UNASSIGNED = ("NEW", "NEEDS_INFO", "DISPATCHING", "ESCALATED")
OPEN = (*UNASSIGNED, "ASSIGNED", "ON_SITE")
RULES = {
    ("NEW", "NEEDS_INFO"): Rule("system", "triage", "question and not critical", "ask"),
    ("NEW", "DISPATCHING"): Rule("system", "triage", "critical or no question", "dispatch"),
    ("NEEDS_INFO", "DISPATCHING"): Rule("system", "answer or timeout", "triaged", "dispatch"),
    ("DISPATCHING", "ESCALATED"): Rule("system", "round", "limit or no candidates", "escalate"),
    ("ESCALATED", "DISPATCHING"): Rule("coordinator", "redispatch", "unassigned", "dispatch"),
    ("ASSIGNED", "ON_SITE"): Rule("volunteer", "reached or can't find", "assigned", "reach"),
    ("ON_SITE", "RESOLVED"): Rule("volunteer coordinator", "outcome", "codes", "close"),
    ("RESOLVED", "DISPATCHING"): Rule("coordinator", "reopen", "within 6h", "new epoch"),
}
for state in ("DISPATCHING", "ESCALATED"):
    RULES[state, "ASSIGNED"] = Rule("volunteer coordinator", "claim", "won", "assign")
for state in ("ASSIGNED", "ON_SITE"):
    actors = "volunteer coordinator" + (" system" if state == "ASSIGNED" else "")
    RULES[state, "DISPATCHING"] = Rule(actors, "release", "assigned", "new epoch")
for state in OPEN:
    RULES[state, "CANCELLED"] = Rule("reporter coordinator", "cancel", "reason and window", "close")
for state in UNASSIGNED:
    RULES[state, "MERGED"] = Rule("coordinator", "duplicate", "open survivor", "merge")


def can_transition(source: str, target: str, actor: str) -> bool:
    rule = RULES.get((source, target))
    return rule is not None and actor in rule.actors.split()
