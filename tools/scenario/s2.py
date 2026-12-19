"""S2, race to accept an offer near Patna Junction."""

from tools.scenario.common import Graphql, Place, send_report

from garmahat.adapters.dynamo import CaseRepository

PIN = (25.6030, 85.1370)
# Two elderly people, wet, on the footpath, no blanket: HIGH or CRITICAL on the stub at
# any apparent temperature below 16 C, so the first round sends 2-3 offers (MEDIUM sends one).
TEXT = "do buzurg log station ke bahar footpath par lete hain, baarish mein bheeg gaye, kambal nahi hai, kaanp rahe hain"
# Spread across Patna so the map shows who is offered and who is not (straight-line ETA,
# walking 1.25 m/s, two-wheeler 6 m/s, car 7 m/s; round 1 = 2 nearest within 4 km and 25 min):
POSITIONS: dict[str, Place] = {
    "priya": (25.6048, 85.1370, "WALKING"),  # 200 m on foot, ~3 min: round 1
    "aman": (25.6030, 85.1490, "TWO_WHEELER"),  # 1.2 km by two-wheeler, ~3 min: round 1
    "neha": (25.6080, 85.1360, "WALKING"),  # 560 m on foot, ~8 min: round 2
    "kabir": (25.5880, 85.1250, "TWO_WHEELER"),  # 2 km by two-wheeler, ~6 min: round 2
    "hema": (25.6225, 85.1440, "WALKING"),  # 2.3 km on foot, ~31 min: too slow, not offered
    "giri": (25.6080, 85.1120, "WALKING"),  # 2.6 km on foot, ~34 min: not offered
    "fiza": (25.6280, 85.1020, "CAR"),  # 4.6 km by car: outside the round-1 radius
    "dev": (25.6440, 85.0950, "WALKING"),  # Digha, 6 km on foot: not offered
}

# SPOT=shelter: Priya and Aman both wait at Golghar Men Night Shelter (25.6123, 85.1396), ~1 km
# from the pin, both on two-wheelers (~3 min): a tie, so both get the round-1 offer and race.
# A few metres apart so both dots show. Neha (~8 min) and Kabir (~6 min) stay round 2.
SHELTER_SPOT = {
    "priya": (25.6124, 85.1395, "TWO_WHEELER"),
    "aman": (25.6122, 85.1397, "TWO_WHEELER"),
}


def roster(spot: str | None) -> dict[str, Place]:
    """The s2 volunteer positions; spot="shelter" puts the racing pair at one shelter."""
    return {**POSITIONS, **SHELTER_SPOT} if spot == "shelter" else POSITIONS


RACE_PROMPT = (
    "Round 1 offers go to the two nearest: Priya (volunteer web view) and Aman (simulated phone). "
    "Tap Accept on both at once; Neha and Kabir are standby for round 2. Hema, Giri, Fiza and Dev are on duty but too far or too slow, so they are not notified."
)


def play(repo: CaseRepository, graphql: Graphql) -> str:
    send_report(repo, graphql, PIN, TEXT)
    return RACE_PROMPT
