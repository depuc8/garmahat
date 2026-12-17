"""Create the fictional Patna fixtures without resetting live state."""

import json
import os
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Any

import boto3
from sim_phones import put_new, seed_phones
from ulid import ULID

from garmahat.adapters.geocode import geohash7
from garmahat.config import Configuration
from garmahat.domain.seed_values import SEED_BAG, seed_free_beds

DATA = Path(__file__).with_name("data")


def seed(table: Any) -> None:
    configuration = Configuration.from_file(DATA / "patna-config.json")
    data = json.loads((DATA / "patna-resources.json").read_bytes(), parse_float=Decimal)
    city = configuration.city
    pk = f"CITY#{city.city_id}"
    zones = {zone.zone_id: zone for zone in configuration.zones}
    if any(row["zoneId"] not in zones for rows in data.values() for row in rows):
        raise ValueError("Patna resource refers to an unknown zone")

    seeded_at = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    seed_phones(table)
    put_new(table, {"PK": pk, "SK": "META", **city.model_dump(by_alias=True)})
    put_new(
        table,
        {
            "PK": pk,
            "SK": f"CONFIG#{city.config_version}",
            **configuration.config.model_dump(by_alias=True),
        },
    )
    for zone in zones.values():
        item = zone.model_dump(by_alias=True)
        put_new(
            table,
            {
                "PK": pk,
                "SK": f"ZONE#{zone.zone_id}",
                "geohash": geohash(item["centroid"]),
                **item,
            },
        )

    for collection, prefix in (
        ("shelters", "SHELTER"),
        ("collectionPoints", "CP"),
        ("hotspots", "HOTSPOT"),
    ):
        for row in data[collection]:
            entity_id = stable_id(city.city_id, prefix, row["id"])
            item = (
                row
                | index_keys(prefix, city.city_id, row["zoneId"], entity_id)
                | {
                    "id": entity_id,
                    "cityId": city.city_id,
                    "geohash": geohash(row["location"]),
                    "PK": f"{prefix}#{entity_id}",
                    "SK": "META",
                }
            )
            if prefix == "SHELTER":
                item.update(
                    freeBeds=seed_free_beds(row),
                    bedsSource="seed",
                    bedsUpdatedAt=seeded_at,
                    active=True,
                    version=1,
                    openingHours="18:00–08:00",
                )
            elif prefix == "CP":
                item.update(reserved={}, version=1, hours="17:00–22:00")
            else:
                item.update(
                    PK=pk,
                    SK=f"HOTSPOT#{entity_id}",
                    source="manual",
                    radius=150,
                    weight=1,
                    centroid=item.pop("location"),
                )
            caretaker = row.get("caretakerId")
            if caretaker:
                item["caretakerParty"] = {"id": caretaker, "role": "shelter", "channel": "sim"}
            put_new(table, item)
            if caretaker:
                link_phone(table, caretaker, entity_id)
    for row in data["volunteers"]:
        pin = zones[row["zoneId"]].centroid.model_dump()
        seed_volunteer(table, city.city_id, row, pin, seeded_at)


def seed_volunteer(table: Any, city: str, row: dict, pin: dict, seeded_at: str) -> None:
    entity_id = stable_id(city, "VOL", row["id"])
    phone = row.get("simPhoneId")
    channel = "sim" if phone else "web"
    item = row | {
        "id": entity_id,
        "volunteerId": entity_id,
        "PK": f"VOL#{entity_id}",
        "SK": "META",
        "cityId": city,
        "activeCount": 0,
        "maxActive": 1,
        "active": True,
        "optIn": True,
        "vettingStatus": "verified",
        "channel": channel,
        "simulated": True,
        "party": {"id": phone or entity_id, "role": "volunteer", "channel": channel},
        "zones": [row["zoneId"]],
        "languages": ["hi", "en"],
        "travelMode": "WALKING",
        "bag": dict(SEED_BAG),
        "version": 1,
        "onDuty": row.get("onDuty", False),
    }
    if item["onDuty"]:
        item.update(
            index_keys("ONDUTY", city, row["zoneId"], entity_id),
            lastPos=pin,
            lastPosAt=seeded_at,
            positionSource="test_pin",
            geohash=geohash(pin),
        )
    put_new(table, item)
    if phone:
        link_phone(table, phone, entity_id)


def stable_id(city: str, kind: str, slug: str) -> str:
    # Stable keys let retries fill missing rows while preserving live state.
    return str(ULID.from_bytes(sha256(f"{city}/{kind}/{slug}".encode()).digest()[:16]))


def index_keys(kind: str, city: str, zone: str, entity_id: str) -> dict:
    return {"GSI2PK": f"{kind}#{city}", "GSI2SK": f"{zone}#{entity_id}"}


def geohash(point: dict) -> str:
    return geohash7(float(point["lat"]), float(point["lng"]))


def link_phone(table: Any, phone_id: str, entity_id: str) -> None:
    table.update_item(
        Key={"PK": f"SIMPHONE#{phone_id}", "SK": "META"},
        UpdateExpression="SET entityId = :id",
        ConditionExpression="attribute_exists(PK) AND (attribute_not_exists(entityId) OR entityId = :id)",
        ExpressionAttributeValues={":id": entity_id},
    )


def main() -> None:
    table = boto3.resource("dynamodb", region_name="ap-south-1").Table(os.environ["TABLE_NAME"])
    seed(table)
    print("Seeded Patna and Simulated phone fixtures")


if __name__ == "__main__":
    main()
