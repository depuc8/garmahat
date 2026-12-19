"""S5, prepare Danapur's seeded shelter for a simulated caretaker bed report."""

from datetime import timedelta
from decimal import Decimal

from tools.scenario.common import CITY, RESET_HINT, ScenarioError, config_writes

from garmahat.adapters.dynamo import CaseRepository, ConditionFailed, encode
from garmahat.services.case import stamp

CARETAKER = "caretaker"
SHELTER_NAME = "Danapur Women Night Shelter"
PROMPT = (
    f'Dashboard: open Shelters → {SHELTER_NAME} → "Request bed count". '
    'Then on the Shelter caretaker phone, record or upload the voice note "aaj saat bed khaali hain". '
    "Expected: free beds 2 → 7 within ~30 s."
)


def prepare(repo: CaseRepository, scale: Decimal) -> None:
    # Seed slugs are converted to stable IDs. The simulated phone holds the shelter's ID.
    phone = repo.read_item(f"SIMPHONE#{CARETAKER}")
    if phone.get("role") != "shelter" or not (sid := phone.get("entityId")):
        raise ScenarioError("Expected the seeded Shelter caretaker phone. " + RESET_HINT)
    pk = f"SHELTER#{sid}"
    stale_at = stamp(repo.clock.now() - timedelta(hours=6))
    for _ in range(4):
        _, writes = config_writes(repo, scale, skip_unchanged=True)
        site = repo.read_item(pk)
        if (
            site.get("cityId") != CITY
            or site.get("name") != SHELTER_NAME
            or site.get("capacity", 0) < 2
        ):
            raise ScenarioError("Expected the seeded Danapur shelter. " + RESET_HINT)
        if (
            site.get("freeBeds") != 2
            or site.get("bedsSource") != "text"
            or not (site.get("bedsUpdatedAt") and site["bedsUpdatedAt"] <= stale_at)
        ):
            writes.append(_stale_beds_update(repo, site, stale_at))
        if not writes:
            return
        try:
            repo.commit(*writes)
        except ConditionFailed:
            continue
        return
    raise ScenarioError("Stage state changed during preparation. " + RESET_HINT)


def _stale_beds_update(repo: CaseRepository, site: dict, stale_at: str) -> dict:
    values = {":free": 2, ":at": stale_at, ":src": "text"}
    guard = ["#capacity >= :free"]
    for field in ("freeBeds", "bedsUpdatedAt", "bedsSource"):
        if field in site:
            previous = f":old_{field}"
            values[previous] = site[field]
            guard.append(f"{field} = {previous}")
        else:
            guard.append(f"attribute_not_exists({field})")
    return {
        "Update": {
            "TableName": repo.table,
            "Key": encode({"PK": site["PK"], "SK": "META"}),
            "UpdateExpression": "SET freeBeds = :free, bedsUpdatedAt = :at, bedsSource = :src",
            "ConditionExpression": " AND ".join(guard),
            "ExpressionAttributeNames": {"#capacity": "capacity"},
            "ExpressionAttributeValues": encode(values),
        }
    }
