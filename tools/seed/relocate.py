"""Move already-seeded Patna places to the coordinates in data/*.json, keeping live state.

The seed never overwrites (put_new). When fixture coordinates change, this updates only
location, geohash, zone and zone index keys of existing shelters, supply points, hotspots,
zone centroids, and on-duty volunteers still at their seed pin. Beds, stock, versions and
everything else are left as they are.
"""

import json
import os
from decimal import Decimal
from typing import Any

import boto3
from patna import DATA, geohash, stable_id

from garmahat.config import Configuration


def relocate(table: Any) -> int:
    configuration = Configuration.from_file(DATA / "patna-config.json")
    data = json.loads((DATA / "patna-resources.json").read_bytes(), parse_float=Decimal)
    city = configuration.city.city_id
    moved = 0
    for zone in configuration.zones:
        centroid = {k: Decimal(str(v)) for k, v in zone.centroid.model_dump().items()}
        moved += _update(
            table,
            {"PK": f"CITY#{city}", "SK": f"ZONE#{zone.zone_id}"},
            {"centroid": centroid, "geohash": geohash(centroid)},
        )
    for collection, prefix in (("shelters", "SHELTER"), ("collectionPoints", "CP")):
        for row in data[collection]:
            entity_id = stable_id(city, prefix, row["id"])
            moved += _update(
                table,
                {"PK": f"{prefix}#{entity_id}", "SK": "META"},
                {
                    "location": row["location"],
                    "geohash": geohash(row["location"]),
                    "zoneId": row["zoneId"],
                    "GSI2SK": f"{row['zoneId']}#{entity_id}",
                },
            )
    for row in data["hotspots"]:
        entity_id = stable_id(city, "HOTSPOT", row["id"])
        moved += _update(
            table,
            {"PK": f"CITY#{city}", "SK": f"HOTSPOT#{entity_id}"},
            {
                "centroid": row["location"],
                "geohash": geohash(row["location"]),
                "zoneId": row["zoneId"],
                "GSI2SK": f"{row['zoneId']}#{entity_id}",
            },
        )
    zones = {zone.zone_id: zone for zone in configuration.zones}
    for row in data["volunteers"]:
        pin = {k: Decimal(str(v)) for k, v in zones[row["zoneId"]].centroid.model_dump().items()}
        moved += _update(
            table,
            {"PK": f"VOL#{stable_id(city, 'VOL', row['id'])}", "SK": "META"},
            {"lastPos": pin, "geohash": geohash(pin)},
            "attribute_exists(PK) AND positionSource = :seedpin",
            {":seedpin": "test_pin"},
        )
    return moved


def _update(
    table: Any,
    key: dict,
    fields: dict,
    condition: str = "attribute_exists(PK)",
    extra: dict | None = None,
) -> int:
    names = {f"#f{i}": name for i, name in enumerate(fields)}
    values = {f":v{i}": value for i, value in enumerate(fields.values())}
    try:
        table.update_item(
            Key=key,
            UpdateExpression="SET " + ", ".join(f"#f{i} = :v{i}" for i in range(len(fields))),
            ConditionExpression=condition,
            ExpressionAttributeNames=names,
            ExpressionAttributeValues=values | (extra or {}),
        )
    except table.meta.client.exceptions.ConditionalCheckFailedException:
        return 0  # not seeded yet (`make seed` creates it there), or a volunteer that moved
    return 1


def main() -> None:
    table = boto3.resource("dynamodb", region_name="ap-south-1").Table(os.environ["TABLE_NAME"])
    print(f"Relocated {relocate(table)} Patna fixture items")


if __name__ == "__main__":
    main()
