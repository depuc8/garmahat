from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError

from garmahat.contracts import Need
from garmahat.domain.entities import Case
from garmahat.services import dispatch
from garmahat.services.ranking import (
    Candidate,
    eligible,
    next_round,
    rank,
    recent_skips,
    stock_required,
)
from garmahat.services.routing import LocationRouteMatrix, Route, StraightLineMatrix
from garmahat.testing.clock import FakeClock

PIN = {"lat": 25, "lng": 85}
META = {
    "state": "DISPATCHING",
    "urgencyLevel": "HIGH",
    "location": {"point": PIN},
    "mode": "real",
    "shortRef": "GM-0001",
    "cityId": "patna",
    "caseId": "C",
    "createdAt": FakeClock().now(),
}
VOL = {
    "volunteerId": "V",
    "cityId": "patna",
    "lastPos": PIN,
    "lastPosAt": FakeClock().now().isoformat(),
    "onDuty": True,
    "activeCount": 0,
    "maxActive": 1,
    "bag": {"blanket": 1},
}


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({}, True),
        ({"onDuty": False}, False),
        ({"cityId": "other"}, False),
        ({"activeCount": 1}, False),
        ({"activeCount": 1, "maxActive": 2}, True),
        ({"bag": {"blanket": 0}}, False),
        ({"bag": {"jacket": 1}}, False),
        ({"lastPos": None}, False),
        ({"lastPosAt": None}, False),
    ],
)
def test_eligibility(changes: dict, expected: bool) -> None:
    assert eligible(VOL | changes, "patna", {"blanket": 1}) is expected


def test_non_stock_needs() -> None:
    needs = [Need(item=item, quantity=1) for item in ("medical_help", "shelter_bed")]
    assert eligible(VOL | {"bag": {}}, "patna", stock_required(needs))


def test_bucket_then_fit_then_workload_then_time_and_id() -> None:
    clock = FakeClock()
    plan = next_round(META, dispatch.DEFAULTS)
    clock.advance(1200)

    def candidate(vid: str, seconds: int, stock: int = 2, count: int = 0) -> Candidate:
        vol = VOL | {"volunteerId": vid, "bag": {"blanket": stock}, "tonightCount": count}
        return rank(vol, {"blanket": 2}, Route(seconds, 0, "cache"), plan, clock.now(), 300, False)

    rows = [
        candidate("next", 120),
        candidate("partial", 1, 1),
        candidate("busy", 3, 2, 1),
        candidate("b", 119),
        candidate("a", 119),
        candidate("fast", 118),
    ]
    assert rows[-1].ranking.stale_penalty_s == 0
    clock.advance(1)
    stale = candidate("stale", 0)
    assert stale.ranking.effective_time_s == 300 and stale.ranking.time_bucket == 2
    assert [r.volunteer_id for r in sorted([stale, *rows], key=Candidate.sort_key)] == [
        "fast",
        "a",
        "b",
        "busy",
        "partial",
        "next",
        "stale",
    ]


def test_widening() -> None:
    rounds = [next_round(META | {"round": i}, dispatch.DEFAULTS) for i in range(3)]
    rounds.append(next_round(META | {"round": 3, "state": "ESCALATED"}, dispatch.DEFAULTS))
    assert [(r.size, r.radius, r.max_travel) for r in rounds] == [
        (2, 4000, 1500),
        (3, 8000, 1500),
        (4, 12000, 1500),
        (5, 18000, 2250),
    ]


def test_skip_until_thirty_minutes_or_no_reachable_alternative() -> None:
    clock = FakeClock()
    repo = Mock(clock=clock)
    case = Case.model_validate(META)
    passed = {"volunteerId": "V", "state": "PASSED", "respondedAt": clock.now().isoformat()}
    other = VOL | {"volunteerId": "W"}
    repo.query.side_effect = lambda pk, *a, **kw: (
        [passed] if pk == "CASE#C" else [{"PK": VOL}, {"PK": other}]
    )
    repo.read_item.side_effect = lambda v: v
    clock.advance(1799)
    assert [c.volunteer_id for c in dispatch.nearest(repo, case, META)] == ["W"]
    other["lastPos"] = {"lat": 25.02, "lng": 85}  # Within radius, too far to walk.
    (only,) = dispatch.nearest(repo, case, META)
    assert only.volunteer_id == "V" and only.ranking.recent_pass_override
    clock.advance(1)
    assert not recent_skips([passed], clock.now())
    assert not dispatch.nearest(repo, case, META)[0].ranking.recent_pass_override


def test_location_direction_bounds_and_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    client = Mock()
    monkeypatch.setattr(dispatch.boto3, "client", lambda service, **kwargs: client)
    router = dispatch.route_matrix(dispatch.DEFAULTS | {"matrix": "location"})
    assert isinstance(router, LocationRouteMatrix)
    straight = dispatch.route_matrix(dispatch.DEFAULTS)
    assert isinstance(straight, StraightLineMatrix)
    origins = [PIN, {"lat": 25.01, "lng": 85}]
    call = client.calculate_route_matrix
    call.return_value = {
        "RouteMatrix": [[{"Duration": 12, "Distance": 65}], [{"Error": "NoRoute"}]]
    }
    assert router.routes("two_wheeler", origins, PIN) == [
        Route(12, 65, "route_matrix"),
        Route(250, 1112, "straight_line_fallback"),
    ]
    call.assert_called_once_with(
        Origins=[{"Position": [85, 25]}, {"Position": [85, 25.01]}],
        Destinations=[{"Position": [85, 25]}],
        RoutingBoundary={"Unbounded": True},
        TravelMode="Scooter",
    )
    call.side_effect = ClientError(
        {"Error": {"Code": "ThrottlingException"}}, "CalculateRouteMatrix"
    )
    assert router.routes("car", origins, PIN) == straight.routes("car", origins, PIN)
    with pytest.raises(ValueError):
        router.routes("walking", [PIN] * 16, PIN)
