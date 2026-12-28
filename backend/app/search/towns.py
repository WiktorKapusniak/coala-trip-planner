"""Towns to sleep in on a long way by car, without asking any source.

towns.csv holds the towns of Europe with at least 60,000 people from https://www.geonames.org
(CC BY 4.0), without the suburbs of bigger ones and without Belarus and Ukraine, which are no places
for a night on the way. Open-Meteo has the same names.
"""

import csv
from dataclasses import dataclass
from functools import cache
from itertools import pairwise, product
from math import log10
from pathlib import Path

from app.search.airports import distance_km
from app.search.places import Place

TOWNS = Path(__file__).parent / "towns.csv"
# The way through a town may be longer than the straight one by this much.
DETOUR = 1.2
# Behind the Channel. On a map it lies on the way from Poland to Spain.
OVERSEAS = {"United Kingdom", "Ireland"}
# Behind the Adriatic. On a map they lie on the way from Poland to Naples.
BALKANS = {
    "Albania",
    "Bosnia and Herzegovina",
    "Bulgaria",
    "Croatia",
    "Greece",
    "Kosovo",
    "Montenegro",
    "North Macedonia",
    "Romania",
    "Serbia",
}
# Two routes through towns nearer than this would be nearly the same.
APART_KM = 80
# How many towns to think about for one night.
CHOICES = 15


@dataclass(frozen=True)
class Halts:
    """Towns to sleep in on a long way, in the order they pass them."""

    towns: list[str]
    # Of driving, one more than the towns: to the first of them, and from the last one to the end.
    minutes: list[int]


def on_the_way(start: Place, end: Place, nights: int, count: int) -> list[tuple[Place, ...]]:
    """Up to `count` rows of towns, one for each night, that divide the way into even parts. The
    best first, and each through other parts of the map. The distances are straight lines, so check
    the drives."""
    here, there = _point(start), _point(end)
    if None in (here, there) or not (straight := distance_km(here, there)):
        return []
    far_from_ends = straight / (nights + 1) / 2
    away = _behind_a_sea({start.country, end.country})
    slots: list[list[tuple[float, Place, int]]] = [[] for _ in range(nights)]
    for town, people in _towns():
        if town.country in away:
            continue
        before, after = distance_km(here, _point(town)), distance_km(_point(town), there)
        if before + after > straight * DETOUR or min(before, after) < far_from_ends:
            continue
        for number, slot in enumerate(slots, 1):
            # How far it is from an even part of the way. A bigger town has more for an evening.
            off = abs(before / (before + after) - number / (nights + 1))
            slot.append((off - 0.05 * log10(people), town, people))
    slots = [sorted(slot, key=lambda choice: choice[0])[:CHOICES] for slot in slots]

    def cost(row: tuple[tuple[float, Place, int], ...]) -> float:
        points = [here, *(_point(town) for _, town, _ in row), there]
        parts = [distance_km(a, b) / straight for a, b in pairwise(points)]
        return max(parts) * (nights + 1) + sum(parts) - 0.2 * sum(log10(p) for *_, p in row)

    found: list[tuple[Place, ...]] = []
    for row in sorted(product(*slots), key=cost):
        towns = tuple(town for _, town, _ in row)
        used = [_point(town) for known in found for town in known]
        near = any(distance_km(_point(town), other) < APART_KM for town in towns for other in used)
        if len(set(towns)) == nights and not near:
            found.append(towns)
        if len(found) == count:
            break
    return found


def _behind_a_sea(ends: set[str | None]) -> set[str]:
    """Countries that are on the way only when it starts or ends there."""
    away = OVERSEAS if OVERSEAS.isdisjoint(ends) else set()
    return away | BALKANS if "Italy" in ends and BALKANS.isdisjoint(ends) else away


def _point(place: Place) -> tuple[float, float] | None:
    if place.latitude is None or place.longitude is None:
        return None
    return place.latitude, place.longitude


@cache
def _towns() -> list[tuple[Place, int]]:
    with TOWNS.open(encoding="utf-8", newline="") as file:
        return [
            (
                Place(row["name"], row["country"], float(row["latitude"]), float(row["longitude"])),
                int(row["population"]),
            )
            for row in csv.DictReader(file)
        ]
