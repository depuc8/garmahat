from datetime import timedelta

import pytest

from garmahat.contracts import Person
from garmahat.domain.shelters import compatible, fresh, recommend
from garmahat.services.case import stamp
from garmahat.testing.clock import FakeClock

MAN = Person(age_group="elderly", sex="male", conditions=[])
WOMAN = Person(age_group="adult", sex="female", conditions=[])
BOY = Person(age_group="child", sex="male", conditions=[])
UNKNOWN = Person(age_group="adult", sex="unknown", conditions=[])


@pytest.mark.parametrize(
    ("rule", "people", "ok"),
    [
        ("female", [MAN], False),
        ("female", [WOMAN, MAN], False),
        ("female", [WOMAN, BOY], True),
        ("female", [BOY], False),
        ("male", [MAN], True),
        ("male", [WOMAN], False),
        ("family", [MAN, BOY], True),
        ("family", [WOMAN], False),
        ("family", [UNKNOWN, BOY], False),
        ("any", [UNKNOWN], True),
        ("assisted", [MAN], False),
    ],
)
def test_compatibility(rule: str, people: list[Person], ok: bool) -> None:
    allowed, reason = compatible([rule], people)
    assert allowed is ok and reason


def test_freshness() -> None:
    clock = FakeClock()
    at = stamp(clock.now())
    clock.advance(239 * 60)
    assert fresh(at, clock.now())
    clock.advance(60)
    assert fresh(at, clock.now())
    clock.advance(60)
    assert not fresh(at, clock.now()) and not fresh(None, clock.now())


def test_recommendation() -> None:
    now = FakeClock().now()
    pin = {"lat": 25, "lng": 85}
    site = {
        "type": "MIXED",
        "active": True,
        "freeBeds": 8,
        "location": pin,
        "bedsUpdatedAt": stamp(now),
    }
    rows = [
        dict(site, id="full", freeBeds=1),
        dict(site, id="closed", active=False),
        dict(site, id="stale", bedsUpdatedAt=stamp(now - timedelta(hours=5))),
        dict(site, id="restricted", type="WOMEN"),
        dict(site, id="far", location=dict(pin, lat=25.06)),
    ]
    args = (rows, pin, [MAN, BOY], 2, {"MIXED": ["any"], "WOMEN": ["female"]}, now)
    assert recommend(*args) is None
    assert recommend(*args, radius_m=7000) == "far"
    rows.append(dict(site, id="near", location=dict(pin, lat=25.01), freeBeds=2))
    assert recommend(*args, radius_m=7000) == "near"
    rows.append(dict(site, id="tie", location=dict(pin, lat=25.01), freeBeds=3))
    assert recommend(*args) == "tie"
