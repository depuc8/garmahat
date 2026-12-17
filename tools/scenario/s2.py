"""S2, race to accept an offer near Patna Junction."""

from tools.scenario.common import Graphql, send_report

from garmahat.adapters.dynamo import CaseRepository

PIN = (25.6030, 85.1370)
POSITIONS = {
    "aman": (25.6030, 85.1371),
    "neha": (25.6080, 85.1360),
    "kabir": (25.5990, 85.1330),
    "priya": (25.6031, 85.1370),
}


def play(repo: CaseRepository, graphql: Graphql) -> str:
    send_report(
        repo, graphql, PIN, "ek aadmi platform ke bahar thand mein kaanp raha hai, kambal nahi hai"
    )
    return "Offers go to Aman, Neha, Kabir and Priya: tap Accept on two phones at once."
