"""SPOT=shelter on scenario s2: Priya and Aman race from the same shelter."""

from tools.scenario import s2

from garmahat.services.routing import StraightLineMatrix, distance

SPEEDS = {"WALKING": 1.25, "TWO_WHEELER": 6.0, "CAR": 7.0}
GOLGHAR_MEN = {"lat": 25.6123, "lng": 85.1396}
PIN = {"lat": s2.PIN[0], "lng": s2.PIN[1]}


def eta(place: tuple) -> int:
    origin = {"lat": place[0], "lng": place[1]}
    return StraightLineMatrix(SPEEDS).routes(place[2], [origin], PIN)[0].seconds


def test_default_roster_is_unchanged() -> None:
    assert s2.roster(None) == s2.POSITIONS
    assert s2.roster("other") == s2.POSITIONS


def test_shelter_spot_puts_the_pair_together_at_golghar() -> None:
    roster = s2.roster("shelter")
    assert set(roster) == set(s2.POSITIONS)
    priya, aman = roster["priya"], roster["aman"]
    pair = [{"lat": p[0], "lng": p[1]} for p in (priya, aman)]
    assert distance(*pair) < 40
    assert all(distance(p, GOLGHAR_MEN) < 30 for p in pair)
    # Same mode, same distance: a near-tie (within 30 s), and both ahead of everyone else,
    # so both get the round-1 offer.
    assert abs(eta(priya) - eta(aman)) < 30
    others = [eta(roster[name]) for name in roster if name not in ("priya", "aman")]
    assert max(eta(priya), eta(aman)) < min(others)
