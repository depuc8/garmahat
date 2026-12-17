"""Seeded starting values. tools/seed and the ops-reset Lambda both read them from here."""

from collections.abc import Mapping

# Items every volunteer's bag holds after seeding. Seeded volunteers start with an empty bag.
SEED_BAG: dict[str, int] = {}


def seed_free_beds(shelter: Mapping[str, object]) -> int:
    """A freshly seeded shelter has every bed free."""
    return int(shelter["capacity"])  # type: ignore[call-overload]
