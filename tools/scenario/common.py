"""Shared stage preparation for the simulated walkthrough."""

from collections.abc import Iterator
from decimal import Decimal
from typing import Any
from uuid import uuid4

from boto3.dynamodb.types import TypeDeserializer
from tools.smoke.smoke import SEND, Graphql
from ulid import ULID

from garmahat.adapters.dynamo import CaseRepository, encode
from garmahat.adapters.geocode import geohash7
from garmahat.config import CityConfig
from garmahat.domain.case_transitions import OPEN
from garmahat.domain.seed_values import SEED_BAG
from garmahat.services.case import stamp

CITY = "patna"
RESET_HINT = "run make walkthrough-reset first"
Point = tuple[float, float]
# A roster entry: (lat, lng) or (lat, lng, travel mode) such as "TWO_WHEELER".
Place = tuple[float, float] | tuple[float, float, str]


class ScenarioError(Exception):
    """A fixed message safe to show to the operator."""


def scan(repo: CaseRepository, prefix: str, *fields: str) -> Iterator[dict]:
    names = {"#pk": "PK", "#sk": "SK"} | {f"#f{i}": name for i, name in enumerate(fields)}
    pages = repo.client.get_paginator("scan").paginate(
        TableName=repo.table,
        ConsistentRead=True,
        FilterExpression="begins_with(#pk, :prefix) AND #sk = :meta",
        ExpressionAttributeValues=encode({":prefix": prefix, ":meta": "META"}),
        ExpressionAttributeNames=names,
        ProjectionExpression=", ".join(names),
    )
    decoder = TypeDeserializer()
    for page in pages:
        for row in page["Items"]:
            yield {key: decoder.deserialize(value) for key, value in row.items()}


def check_quiet(repo: CaseRepository, force: bool, reporter: str | None = None) -> None:
    if force and reporter is None:
        return
    session = repo.read_item(f"SESSION#sim#{reporter}") if reporter else {}
    for case in scan(repo, "CASE#", "state", "mode"):
        if case.get("state") not in OPEN:
            continue
        if not force and case.get("mode", "real") == "real":
            raise ScenarioError(RESET_HINT)
        # The current session can point to a later case, so also check case reporter links.
        if reporter and (
            case["PK"] == f"CASE#{session.get('caseId')}"
            or repo.read_item(case["PK"], f"REPORTER#{reporter}").get("channel") == "sim"
        ):
            raise ScenarioError(RESET_HINT)


def config_writes(
    repo: CaseRepository, scale: Decimal, *, skip_unchanged: bool = False
) -> tuple[CityConfig, list[dict]]:
    pk = f"CITY#{CITY}"
    version = repo.read_item(pk)["configVersion"]
    fields = repo.read_item(pk, f"CONFIG#{version}")
    config = CityConfig.model_validate(fields | {"timerScale": scale})
    if skip_unchanged and fields.get("timerScale") == scale:
        return config, []
    fields.pop("PK")
    fields.pop("SK")
    fields["timerScale"] = scale
    return config, [
        repo.put(pk, f"CONFIG#{version + 1}", **fields),
        {
            "Update": {
                "TableName": repo.table,
                "Key": encode({"PK": pk, "SK": "META"}),
                "UpdateExpression": "SET configVersion = :next",
                "ConditionExpression": "configVersion = :previous",
                "ExpressionAttributeValues": encode({":next": version + 1, ":previous": version}),
            }
        },
    ]


def volunteer_writes(repo: CaseRepository, positions: dict[str, Place]) -> list[dict]:
    roster = [
        row
        for row in scan(
            repo, "VOL#", "cityId", "onDuty", "simulated", "simPhoneId", "name", "channel"
        )
        if row.get("cityId") == CITY
    ]
    selected = {}
    for name, point in positions.items():
        matches = [
            row
            for row in roster
            if row.get("simulated")
            and (
                (row.get("channel") == "sim" and row.get("simPhoneId") == name)
                # Web-view volunteers (Priya and the extra on-duty crowd) are matched by name.
                or (row.get("channel") == "web" and str(row.get("name", "")).lower() == name)
            )
        ]
        if len(matches) != 1:
            raise ScenarioError("Expected one seeded volunteer for each walkthrough role.")
        selected[matches[0]["PK"]] = point

    writes = []
    at = stamp(repo.clock.now())
    for row in roster:
        pk = row["PK"]
        point = selected.get(pk)
        if point is None and not row.get("onDuty"):
            continue
        if not row.get("simulated"):
            raise ScenarioError("Put non-simulated volunteers off duty before starting.")
        vol = repo.read_item(pk)
        writes.extend(prepare_volunteer(repo, vol, point, at))
    return writes


def prepare_volunteer(repo: CaseRepository, vol: dict, place: Place | None, at: str) -> list[dict]:
    point: Point | None = (place[0], place[1]) if place is not None else None
    # Compare the same state that duty changes, bag updates and claims can modify.
    fields: dict[str, Any] = {"onDuty": point is not None}
    if place is not None and len(place) == 3:
        fields["travelMode"] = place[2]
    removes = ["GSI2PK", "GSI2SK"]
    guarded = ["version", "onDuty"]
    ledger = []
    if point is not None:
        if not vol.get("active"):
            raise ScenarioError("A walkthrough volunteer is inactive.")
        if (held := vol.get("activeCaseId")) and repo.read(held).get("state") in OPEN:
            raise ScenarioError(RESET_HINT)
        lat, lng = point
        fields.update(
            lastPos={"lat": Decimal(str(lat)), "lng": Decimal(str(lng))},
            lastPosAt=at,
            geohash=geohash7(lat, lng),
            positionSource="map_pin" if vol["channel"] == "web" else "test_pin",
            bag=dict(SEED_BAG),
            activeCount=0,
            GSI2PK=f"ONDUTY#{CITY}",
            GSI2SK=f"{(vol.get('zones') or ['none'])[0]}#{vol['volunteerId']}",
        )
        removes = ["activeCaseId", "lastPosAccuracyM"]
        guarded += ["active", "activeCount", "activeCaseId", "bag", "lastPosAt"]
        bag = vol.get("bag", {})
        for item in sorted(bag.keys() | SEED_BAG.keys()):
            balance = SEED_BAG.get(item, 0)
            if delta := balance - bag.get(item, 0):
                ledger.append(
                    repo.put(
                        f"HOLDER#{vol['PK']}",
                        f"LEDGER#{at}#{ULID()}",
                        item=item,
                        qty=delta,
                        reason="WALKTHROUGH_RESET",
                        ref="scenario",
                        actor="scenario",
                        balanceAfter=balance,
                        at=at,
                    )
                )

    names = {f"#{key}": key for key in fields.keys() | set(removes) | set(guarded)}
    values = {f":new_{key}": value for key, value in fields.items()} | {":one": 1}
    conditions = ["attribute_exists(PK)"]
    for key in guarded:
        if key in vol:
            conditions.append(f"#{key} = :old_{key}")
            values[f":old_{key}"] = vol[key]
        else:
            conditions.append(f"attribute_not_exists(#{key})")
    sets = ", ".join(f"#{key} = :new_{key}" for key in fields)
    remove = ", ".join(f"#{key}" for key in removes)
    update = {
        "TableName": repo.table,
        "Key": encode({"PK": vol["PK"], "SK": "META"}),
        "UpdateExpression": f"SET {sets} REMOVE {remove} ADD #version :one",
        "ConditionExpression": " AND ".join(conditions),
        "ExpressionAttributeNames": names,
        "ExpressionAttributeValues": encode(values),
    }
    return [{"Update": update}, *ledger]


def send_report(repo: CaseRepository, graphql: Graphql, point: Point, message: str) -> None:
    def send(**content: object) -> None:
        data = {"phoneId": "riya", "clientRequestId": str(uuid4()), **content}
        if not graphql(SEND, {"input": data}, 5).get("simSend"):
            raise ScenarioError("Simulated phone send failed. " + RESET_HINT)

    session = "SESSION#sim#riya"
    previous = repo.read_item(session)
    lat, lng = point
    send(kind="location", location={"lat": lat, "lng": lng})
    # simSend acknowledges the publish, so wait for intake to commit the pin before sending text.
    for _ in range(30):
        current = repo.read_item(session)
        if current and current != previous:
            send(kind="text", text=message)
            return
        repo.clock.sleep(0.2)
    raise ScenarioError("Simulated phone pin did not reach intake. " + RESET_HINT)
