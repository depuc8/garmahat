"""S3, leave the offers unanswered near Gandhi Maidan."""

from tools.scenario.common import Graphql, send_report

from garmahat.adapters.dynamo import CaseRepository
from garmahat.config import CityConfig

PIN = (25.6196, 85.1452)
POSITIONS = {"kabir": (25.6200, 85.1450)}


def play(repo: CaseRepository, graphql: Graphql, config: CityConfig) -> str:
    send_report(repo, graphql, PIN, "ek aadmi thand mein kaanp raha hai, kambal nahi hai")
    seconds = max(1, round(config.timers.get("dispatchLadderS", 720) * config.timer_scale))
    return f"Leave Kabir's offers unanswered. Expect escalation {seconds} s after the first offer."
