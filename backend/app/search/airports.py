"""Airports near a city, without asking any source.

airports.csv holds the airports with regular flights from https://ourairports.com/data (public
domain): large and medium ones with an IATA code, and their official names.
"""

import csv
import re
from dataclasses import replace
from functools import cache
from math import asin, cos, radians, sin, sqrt
from pathlib import Path

from app.search.places import Place

AIRPORTS = Path(__file__).parent / "airports.csv"
# Katowice is 58 km from the airport in Kraków, and that is already another city.
NEAR_KM = 50
FAR_KM = 100
# Kiwi may offer an airport further away, such as Memmingen for Munich, but not in another country.
WRONG_KM = 200


def airports_of(place: Place) -> list[str]:
    """Codes of all airports of a city, the nearest first.

    A town without its own airport, gets the nearest one.
    """
    if re.fullmatch(r"[A-Z]{3}", place.name) and place.country is None:
        return [place.name]
    if place.latitude is None or place.longitude is None:
        return []
    here = (place.latitude, place.longitude)
    found = sorted((distance_km(here, there), code) for code, there in _airports().items())
    near = [code for km, code in found if km <= NEAR_KM]
    return near or [code for km, code in found[:1] if km <= FAR_KM]


def is_near(code: str, place: Place) -> bool:
    """False when a source has confused the city. Unknown airports get the benefit of the doubt."""
    there = _airports().get(code)
    if there is None or place.latitude is None or place.longitude is None:
        return True
    return distance_km((place.latitude, place.longitude), there) <= WRONG_KM


def located(place: Place) -> Place:
    """The same place with coordinates, when it is only the code of an airport."""
    there = _airports().get(place.name)
    if place.latitude is not None or there is None:
        return place
    return replace(place, latitude=there[0], longitude=there[1])


def km_to(code: str, place: Place) -> float | None:
    """How far an airport is from a city, or None when nobody knows where one of them is."""
    there = _airports().get(code)
    if there is None or place.latitude is None or place.longitude is None:
        return None
    return distance_km((place.latitude, place.longitude), there)


def distance_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    (lat1, lon1), (lat2, lon2) = [tuple(map(radians, point)) for point in (a, b)]
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371 * asin(sqrt(h))


def name_of(code: str) -> str | None:
    """The official name in English, for sources that do not know the codes."""
    return _names().get(code)


@cache
def _names() -> dict[str, str]:
    with AIRPORTS.open(encoding="utf-8") as file:
        return {row["code"]: row["name"] for row in csv.DictReader(file)}


@cache
def _airports() -> dict[str, tuple[float, float]]:
    with AIRPORTS.open(encoding="utf-8") as file:
        return {
            row["code"]: (float(row["latitude"]), float(row["longitude"]))
            for row in csv.DictReader(file)
        }
