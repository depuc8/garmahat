"""S2, race to accept an offer near Patna Junction."""

from tools.scenario.common import Graphql, send_report

from garmahat.adapters.dynamo import CaseRepository

PIN = (25.6030, 85.1370)
# Two elderly people, wet, on the footpath, no blanket: HIGH or CRITICAL on the stub at
# any apparent temperature below 16 C, so the first round sends 2-3 offers (MEDIUM sends one).
TEXT = "do buzurg log station ke bahar footpath par lete hain, baarish mein bheeg gaye, kambal nahi hai, kaanp rahe hain"
POSITIONS = {
    "aman": (25.6030, 85.1371),
    "neha": (25.6080, 85.1360),
    "kabir": (25.5990, 85.1330),
    "priya": (25.6031, 85.1370),
}


RACE_PROMPT = (
    "Round 1 offers go to the two nearest: Priya (volunteer web view) and Aman (simulated phone). "
    "Tap Accept on both at once; Neha and Kabir are standby for round 2."
)


def play(repo: CaseRepository, graphql: Graphql) -> str:
    send_report(repo, graphql, PIN, TEXT)
    return RACE_PROMPT
