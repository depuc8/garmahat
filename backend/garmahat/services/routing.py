"""One matrix per travel mode, from volunteer origins to a single case."""

from dataclasses import dataclass
from math import asin, cos, radians, sin, sqrt
from typing import Any, NamedTuple, Protocol

from botocore.exceptions import BotoCoreError, ClientError

MODES = {"walking": "Pedestrian", "two_wheeler": "Scooter", "car": "Car"}
MAX_ORIGINS = 15


def distance(a: dict, b: dict) -> float:
    first, second = (radians(float(p["lat"])) for p in (a, b))
    delta = radians(float(a["lng"]) - float(b["lng"]))
    h = sin((first - second) / 2) ** 2 + cos(first) * cos(second) * sin(delta / 2) ** 2
    return 12_742_000 * asin(sqrt(min(1, h)))


class Route(NamedTuple):
    seconds: int
    meters: int
    source: str


class RouteMatrix(Protocol):
    def routes(self, mode: str, origins: list[dict], target: dict) -> list[Route]: ...


@dataclass
class StraightLineMatrix:
    speeds: dict[str, float]

    def routes(self, mode: str, origins: list[dict], target: dict) -> list[Route]:
        meters = (distance(origin, target) for origin in origins)
        return [
            Route(round(m * 1.35 / self.speeds[mode]), round(m), "straight_line_fallback")
            for m in meters
        ]


@dataclass
class LocationRouteMatrix:
    client: Any
    fallback: StraightLineMatrix

    def routes(self, mode: str, origins: list[dict], target: dict) -> list[Route]:
        if not 1 <= len(origins) <= MAX_ORIGINS:
            raise ValueError("Expected 1–15 origins")

        def waypoint(point: dict) -> dict:
            return {"Position": [float(point["lng"]), float(point["lat"])]}

        routes = self.fallback.routes(mode, origins, target)
        try:
            response = self.client.calculate_route_matrix(
                Origins=[waypoint(p) for p in origins],
                Destinations=[waypoint(target)],
                RoutingBoundary={"Unbounded": True},
                TravelMode=MODES[mode],
            )
        except (BotoCoreError, ClientError, TimeoutError):
            return routes
        for i, row in enumerate(response.get("RouteMatrix", [])[: len(routes)]):
            if row and not row[0].get("Error"):
                cell = row[0]
                if cell.get("Duration", -1) >= 0 and cell.get("Distance", -1) >= 0:
                    routes[i] = Route(cell["Duration"], cell["Distance"], "route_matrix")
        return routes
