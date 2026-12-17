from garmahat.domain.case_transitions import OPEN, UNASSIGNED, can_transition
from garmahat.domain.offer_transitions import can_transition as offer


def test_edges() -> None:
    for source in OPEN:
        assert can_transition(source, "CANCELLED", "reporter")
        assert can_transition(source, "CANCELLED", "coordinator")
        assert can_transition(source, "MERGED", "coordinator") == (source in UNASSIGNED)
        assert not can_transition(source, "RESOLVED", "reporter")
    for source, target, actor in [
        ("NEW", "NEEDS_INFO", "system"),
        ("NEW", "DISPATCHING", "system"),
        ("NEEDS_INFO", "DISPATCHING", "system"),
        ("DISPATCHING", "ESCALATED", "system"),
        ("DISPATCHING", "ASSIGNED", "volunteer"),
        ("ESCALATED", "ASSIGNED", "coordinator"),
        ("ASSIGNED", "ON_SITE", "volunteer"),
        ("ASSIGNED", "DISPATCHING", "system"),
        ("ON_SITE", "DISPATCHING", "volunteer"),
        ("ON_SITE", "RESOLVED", "volunteer"),
        ("RESOLVED", "DISPATCHING", "coordinator"),
    ]:
        assert can_transition(source, target, actor)
    assert not can_transition("NEW", "RESOLVED", "volunteer")
    assert not can_transition("CANCELLED", "DISPATCHING", "coordinator")
    for target in ("ACCEPTED", "LOST_RACE", "PASSED", "EXPIRED", "WITHDRAWN"):
        assert offer(
            "PENDING", target, "system" if target in ("EXPIRED", "WITHDRAWN") else "volunteer"
        )
        assert not offer(target, "PASSED", "volunteer")
        assert not offer("PENDING", target, "reporter")
