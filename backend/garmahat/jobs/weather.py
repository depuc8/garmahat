"""Refresh the latest Patna weather snapshots from Open-Meteo."""

import json
import logging
import os
from collections.abc import Callable
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from http.client import HTTPException
from typing import Any
from urllib.parse import urlencode
from urllib.request import urlopen
from zoneinfo import ZoneInfo

import boto3

from garmahat.config import Configuration

ATTRIBUTION = "Weather data by Open-Meteo.com (CC BY 4.0)"
API = "https://api.open-meteo.com/v1/forecast"
TIMEOUT = 5
CITY_ID = "patna"
log = logging.getLogger(__name__)


def fetch_json(url: str, *, timeout: float) -> object:
    with urlopen(url, timeout=timeout) as response:
        return json.load(response, parse_float=Decimal)


def utc_stamp(at: datetime) -> str:
    return at.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def snapshot(report: dict, local_now: datetime) -> dict:
    def temperature(value: object) -> Decimal:
        if not isinstance(value, (int, float, Decimal)) or isinstance(value, bool):
            raise TypeError("Missing weather reading")
        result = Decimal(str(value))
        if not result.is_finite():
            raise ValueError("Non-finite weather reading")
        return result

    current = report["current"]
    observed = datetime.fromisoformat(current["time"]).replace(tzinfo=local_now.tzinfo)
    # The night ends at 08:00 IST. Before then, use the night already underway.
    night = local_now.date()
    if local_now.hour < 8:
        night -= timedelta(days=1)
    start = datetime.combine(night, time(18))
    end = start + timedelta(hours=14)
    hourly = report["hourly"]
    readings = [
        temperature(value)
        for at, value in zip(hourly["time"], hourly["temperature_2m"], strict=True)
        if start <= datetime.fromisoformat(at) < end
    ]
    if len(readings) != 14:
        raise ValueError("Incomplete overnight forecast")
    return {
        "temperatureC": temperature(current["temperature_2m"]),
        "apparentC": temperature(current["apparent_temperature"]),
        "tonightMinC": min(readings),
        "observedAt": utc_stamp(observed),
        "fetchedAt": utc_stamp(local_now),
        "attribution": ATTRIBUTION,
    }


def refresh(table: Any, http: Callable[..., object], *, now: datetime) -> int:
    city = Configuration.from_table(table, CITY_ID)
    local_now = now.astimezone(ZoneInfo(city.city.timezone))
    params = urlencode(
        {
            "latitude": ",".join(str(zone.centroid.lat) for zone in city.zones),
            "longitude": ",".join(str(zone.centroid.lng) for zone in city.zones),
            "current": "temperature_2m,apparent_temperature",
            "hourly": "temperature_2m,apparent_temperature",
            "daily": "temperature_2m_min",
            "timezone": city.city.timezone,
            "forecast_days": 2,
            "past_days": 1,
        }
    )
    try:
        response = http(f"{API}?{params}", timeout=TIMEOUT)
        reports = response if isinstance(response, list) else [response]
        snapshots = [
            (zone.zone_id, snapshot(report, local_now))
            for zone, report in zip(city.zones, reports, strict=True)
        ]
    except (HTTPException, OSError, ValueError, KeyError, TypeError):
        log.warning("Weather refresh failed for cityId=%s", CITY_ID)
        return 0

    written = 0
    for zone_id, item in snapshots:
        try:
            table.put_item(
                Item={"PK": f"CITY#{CITY_ID}", "SK": f"WX#{zone_id}", **item},
                ConditionExpression="attribute_not_exists(PK) OR "
                "(observedAt <= :observed AND fetchedAt < :fetched)",
                ExpressionAttributeValues={
                    ":observed": item["observedAt"],
                    ":fetched": item["fetchedAt"],
                },
            )
            written += 1
        except table.meta.client.exceptions.ConditionalCheckFailedException:
            continue
    return written


def handler(event: dict, context: Any) -> dict[str, int]:
    table = boto3.resource("dynamodb", region_name="ap-south-1").Table(os.environ["TABLE_NAME"])
    return {"updated": refresh(table, fetch_json, now=datetime.now(UTC))}
