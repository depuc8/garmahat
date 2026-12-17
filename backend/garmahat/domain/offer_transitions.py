"""Only a pending offer can be answered or retired (§5.2)."""

RULES = {
    "ACCEPTED": ("volunteer", "coordinator"),
    "LOST_RACE": ("volunteer", "coordinator"),
    "PASSED": ("volunteer",),
    "EXPIRED": ("system", "volunteer"),
    "WITHDRAWN": ("system",),
}


def can_transition(source: str, target: str, actor: str) -> bool:
    return source == "PENDING" and actor in RULES.get(target, ())
