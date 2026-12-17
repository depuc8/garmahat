"""Versioned city configuration shared by the seed command and runtime jobs."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

from boto3.dynamodb.conditions import Key
from pydantic import BaseModel, ConfigDict, Field, PositiveInt, field_validator
from pydantic.alias_generators import to_camel


class ConfigModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")


class Point(ConfigModel):
    lat: Decimal = Field(ge=-90, le=90)
    lng: Decimal = Field(ge=-180, le=180)


class Polygon(ConfigModel):
    type: Literal["Polygon"] = "Polygon"
    coordinates: list[list[list[Decimal]]]


class City(ConfigModel):
    city_id: str
    name: str
    timezone: str
    boundary: Polygon
    config_version: PositiveInt

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, timezone: str) -> str:
        ZoneInfo(timezone)
        return timezone


class Zone(ConfigModel):
    zone_id: str
    name: str
    centroid: Point
    polygon: Polygon


class Thresholds(ConfigModel):
    medium: int = Field(ge=0, le=100)
    high: int = Field(ge=0, le=100)
    critical: int = Field(ge=0, le=100)


class Item(ConfigModel):
    label: str
    synonyms: list[str]


class CityConfig(ConfigModel):
    thresholds: Thresholds
    items: dict[str, Item] = Field(min_length=1)
    timer_scale: Decimal = Field(gt=0)
    timers: dict[str, PositiveInt]
    languages: list[Literal["hi-IN", "en-IN"]] = Field(min_length=1)
    shelter_rules: dict[str, list[str]]
    recommendation_radius_m: PositiveInt = 5000


class Configuration(ConfigModel):
    city: City
    config: CityConfig
    zones: list[Zone] = Field(min_length=1)

    @classmethod
    def from_file(cls, path: Path) -> Configuration:
        return cls.model_validate_json(path.read_bytes())

    @classmethod
    def from_table(cls, table: Any, city_id: str) -> Configuration:
        pk = f"CITY#{city_id}"
        city = table.get_item(Key={"PK": pk, "SK": "META"}, ConsistentRead=True)["Item"]
        config = table.get_item(
            Key={"PK": pk, "SK": f"CONFIG#{city['configVersion']}"}, ConsistentRead=True
        )["Item"]
        query = {
            "KeyConditionExpression": Key("PK").eq(pk) & Key("SK").begins_with("ZONE#"),
            "ConsistentRead": True,
        }
        zones = []
        while True:
            page = table.query(**query)
            zones.extend(page["Items"])
            if "LastEvaluatedKey" not in page:
                return cls.model_validate({"city": city, "config": config, "zones": zones})
            query["ExclusiveStartKey"] = page["LastEvaluatedKey"]
