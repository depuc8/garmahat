from __future__ import annotations

from decimal import Decimal
from typing import Protocol

import boto3
from botocore.client import BaseClient
from botocore.config import Config

from garmahat.contracts import Location


class Geocoder(Protocol):
    def reverse(self, lat: float, lng: float) -> str: ...


class CoordinateGeocoder:
    def reverse(self, lat: float, lng: float) -> str:
        return f"near {lat},{lng}"


class AmazonLocationGeocoder:
    def __init__(self, client: BaseClient) -> None:
        self.client = client

    @classmethod
    def from_region(cls) -> AmazonLocationGeocoder:
        config = Config(connect_timeout=1.5, read_timeout=1.5, retries={"total_max_attempts": 1})
        return cls(boto3.client("geo-places", region_name="ap-south-1", config=config))

    def reverse(self, lat: float, lng: float) -> str:
        response = self.client.reverse_geocode(QueryPosition=[lng, lat], MaxResults=1)
        return response["ResultItems"][0]["Address"]["Label"]


def geohash7(lat: float, lng: float) -> str:
    alphabet = "0123456789bcdefghjkmnpqrstuvwxyz"
    low, high = [-180, -90], [180, 90]
    result = ""
    bits = 0
    for i in range(35):
        axis = i % 2
        mid = (low[axis] + high[axis]) / 2
        upper = (lng, lat)[axis] >= mid
        (low if upper else high)[axis] = mid
        bits = (bits << 1) | upper
        if i % 5 == 4:
            result += alphabet[bits]
            bits = 0
    return result


def locate(pin: Location, geocoder: Geocoder) -> dict:
    lat, lng = pin.lat, pin.lng
    try:
        address = geocoder.reverse(lat, lng)
    except Exception:  # noqa: BLE001 - no client failure should drop a pin
        address = CoordinateGeocoder().reverse(lat, lng)
    return {
        "point": {"lat": Decimal(str(lat)), "lng": Decimal(str(lng))},
        "geohash7": geohash7(lat, lng),
        "address": address,
        "source": pin.source,
    }
