"""Where the beaches are, from OpenStreetMap. Free and without a key, but often busy."""

import asyncio
import logging
from math import cos, hypot, radians
from typing import Any

import httpx

from app.search.places import Place
from app.search.providers.base import ProviderError

# The same data on two public servers. When the first one is busy, the other usually is not.
SERVERS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
)
ROUNDS = 4
RADIUS = 12_000  # metres
# The servers refuse a client without a name.
HEADERS = {"User-Agent": "travel-app/1.0"}
QUERY = "[out:json][timeout:10];nwr[natural=beach](around:{radius},{lat},{lon});out geom qt 500;"
METRES_PER_DEGREE = 111_320

Point = tuple[float, float]  # latitude, longitude

log = logging.getLogger(__name__)


class Beaches:
    def __init__(self, client: httpx.AsyncClient, pause: float = 1.5) -> None:
        self._client, self._pause = client, pause
        # Beaches do not move, so an answer is good until the app restarts.
        self._asked: dict[Place, asyncio.Task[list[Point]]] = {}

    async def around(self, place: Place) -> list[Point]:
        """Points along the edges of all beaches near the place.

        A caller who gives up does not stop the question: the next one gets the answer at once.
        """
        task = self._asked.get(place)
        if task is None or (task.done() and (task.cancelled() or task.exception())):
            task = self._asked[place] = asyncio.create_task(self._ask(place))
        return await asyncio.shield(task)

    async def _ask(self, place: Place) -> list[Point]:
        query = QUERY.format(radius=RADIUS, lat=place.latitude, lon=place.longitude)
        # A busy server refuses at once and may agree a moment later.
        for number, server in enumerate(SERVERS * ROUNDS):
            if number:
                await asyncio.sleep(self._pause)
            try:
                response = await self._client.post(
                    server, data={"data": query}, headers=HEADERS, timeout=6
                )
                response.raise_for_status()
                return [p for e in response.json()["elements"] for p in _points(e)]
            except (httpx.HTTPError, ValueError, KeyError) as error:
                log.info("Beaches: %s does not answer: %s", server, type(error).__name__)
        raise ProviderError("Nie udało się sprawdzić odległości od plaży")


def _points(element: dict[str, Any]) -> list[Point]:
    """A beach is one point, an outline, or a group of outlines."""
    if element["type"] == "node":
        return [(element["lat"], element["lon"])]
    outlines = [element, *element.get("members", [])]
    return [(p["lat"], p["lon"]) for o in outlines for p in o.get("geometry") or [] if p]


def distance(one: Point, other: Point) -> float:
    """Metres in a straight line. Exact enough within one city."""
    north = (one[0] - other[0]) * METRES_PER_DEGREE
    east = (one[1] - other[1]) * METRES_PER_DEGREE * cos(radians(one[0]))
    return hypot(north, east)


def closest(here: Point, points: list[Point]) -> Point | None:
    return min(points, key=lambda p: distance(here, p), default=None)


def nearest(here: Point, points: list[Point]) -> int | None:
    point = closest(here, points)
    return None if point is None else round(distance(here, point))
