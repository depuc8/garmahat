"""Seeded starting values. tools/seed and the ops-reset Lambda both read them from here."""

from collections.abc import Mapping

# What every volunteer's bag holds after seeding (items from patna-config.json). Dispatch needs
# bag[item] > 0 to offer a case, and the outcome transaction decrements it.
SEED_BAG: dict[str, int] = {
    "blanket": 4,
    "cap_socks": 4,
    "jacket": 2,
    "ground_mat": 2,
    "hot_meal": 2,
}


def seed_free_beds(shelter: Mapping[str, object]) -> int:
    """A freshly seeded shelter has every bed free."""
    return int(shelter["capacity"])  # type: ignore[call-overload]
