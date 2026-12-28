"""Rough prices of many destinations at once. Plain code, no language model and no SerpApi."""

import asyncio
from collections.abc import Awaitable, Callable, Iterable
from datetime import UTC, date, datetime
from decimal import Decimal
from itertools import chain, zip_longest
from typing import Any

from pydantic import BaseModel, Field, computed_field

from app.agent.compare import stay_cautions
from app.agent.finder import is_shared
from app.agent.hire import find_hires
from app.agent.road import find_road
from app.agent.state import TripBrief
from app.search.engine import SearchEngine
from app.search.providers.base import ProviderError
from app.search.schemas import CityFlight, RoadOffer, StayOffer

# Pricing the stays in one city takes about ten seconds, all cities at the same time.
MAX_CITIES = 8
# A few more, because some of them will turn out to be rejected or unknown.
MAX_CANDIDATES = 14
RATING = "8.0"
MIN_REVIEWS = 50
# A slow source must not hold back the answer: the rest is enough to choose from.
PATIENCE = 20
NO_FLIGHTS = "no flights on these dates, or the source does not know such an area"


class Area(BaseModel):
    name: str = Field(
        min_length=2,
        max_length=60,
        description="In English: a city, an island, a region or a country, such as Sicily. "
        "Europe or anywhere means the cheapest flights from the whole area",
    )
    country: str | None = Field(
        None, description="The country it is in, in English. Leave out for a country or more"
    )


class Idea(BaseModel):
    """One destination with a rough cost for the whole group."""

    name: str  # Polish, such as "Katania, Włochy"
    # In English, as the flight source calls it, to ask about the same city again.
    city: str | None = None
    country: str | None = None
    departure: date
    back: date
    from_airport: str | None = None
    stops: int | None = None
    flight_price: Decimal | None = None
    # There and back in their own car: the fuel and the tolls.
    road_price: Decimal | None = None
    road_km: int | None = None
    # Only one way.
    road_minutes: int | None = None
    # A car hired there, or the camper that takes them from home.
    hire_price: Decimal | None = None
    camper: bool = False
    # They want a car there, and nobody knows its price, so it is not in the total.
    hire_missing: bool = False
    stay_price: Decimal
    # What to check about the stay behind the price, in Polish.
    cautions: list[str] = []
    # What the card showed before the trip note changed.
    old_price: Decimal | None = None
    checked_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @computed_field
    @property
    def total_price(self) -> Decimal:
        ways = (self.flight_price, self.road_price, self.hire_price)
        return self.stay_price + sum((price for price in ways if price), Decimal())


async def explore(
    engine: SearchEngine, trip: TripBrief, areas: list[Area], report: Callable[[str], None]
) -> tuple[list[Idea], dict[str, str]]:
    """Ideas, and the areas without any, with the reason in English for the model.

    `trip` has everything but the destination. Raises ProviderError when all sources fail.
    """
    if trip.transport == "plane":
        report("Sprawdzam, dokąd są dobre loty")
        found = await _answers(_flights(engine, trip, area) for area in areas)
    else:
        found = [[CityFlight(city=a.name, country=a.country, flight=None)] for a in areas]
    # The best of every area first, then the second best, so one area cannot fill the list.
    flights = [f for f in chain(*zip_longest(*(cities or [] for cities in found))) if f]
    places = list({(f.city, f.country): f for f in reversed(flights)}.values())[::-1]
    places = places[:MAX_CANDIDATES]
    names = await asyncio.gather(
        *(engine.polish_name(p.city, p.country) for p in places), return_exceptions=True
    )
    named = []
    for name, place in zip(names, places, strict=True):
        if isinstance(name, str) and not trip.has_rejected(name):
            named.append((name, place))
        elif isinstance(name, BaseException) and not isinstance(name, ProviderError):
            raise name
    ideas: list[Idea] = []
    if named:
        report("Szacuję ceny noclegów")
        priced = await _answers(
            _with_stay(engine, trip, name, place) for name, place in named[:MAX_CITIES]
        )
        ideas = [idea for idea in priced if idea]
    missing = {}
    with_price = {(idea.city, idea.country) for idea in ideas}
    with_name = {(place.city, place.country) for _, place in named}
    for area, cities in zip(areas, found, strict=True):
        here = {(c.city, c.country) for c in cities or []}
        if cities is None:
            missing[area.name] = "the source did not answer"
        elif not here:
            missing[area.name] = NO_FLIGHTS
        elif not here & with_name:
            missing[area.name] = "turned down before or not known as a city"
        elif not here & with_price:
            missing[area.name] = "no well rated stay with a price on these dates" + (
                " or no way by car" if trip.by_road else ""
            )
    return sorted(ideas, key=lambda idea: idea.total_price), missing


async def recheck(
    engine: SearchEngine, trip: TripBrief, ideas: list[Idea], report: Callable[[str], None]
) -> list[Idea]:
    """The same places for a changed trip note, such as another airport or one more person."""
    report("Przeliczam miejsca, które już widzisz")
    found = await _answers(_again(engine, trip, idea) for idea in ideas)
    return sorted(filter(None, found), key=lambda idea: idea.total_price)


async def _again(engine: SearchEngine, trip: TripBrief, idea: Idea) -> Idea | None:
    place = CityFlight(city=idea.city, country=idea.country, flight=None)
    if trip.transport == "plane":
        flights = await _flights(engine, trip, Area(name=idea.city, country=idea.country))
        place = next((f for f in flights if f.city == idea.city), None)
        if place is None:
            return None
    new = await _with_stay(engine, trip, idea.name, place)
    return new and new.model_copy(update={"old_price": idea.total_price})


async def _flights(engine: SearchEngine, trip: TripBrief, area: Area) -> list[CityFlight]:
    query = trip.model_copy(update={"destination": area.name}).flight_query()
    return await engine.explore(query, area.country)


async def _with_stay(
    engine: SearchEngine, trip: TripBrief, name: str, place: CityFlight
) -> Idea | None:
    flight = place.flight
    check_in, check_out = flight.dates if flight else (trip.departure_date, trip.return_date)
    query = trip.model_copy(update={"destination": name}).stay_query(check_in, check_out, RATING)
    here = trip.model_copy(
        update={
            "destination": name,
            "route": [],
            "departure_date": check_in,
            "return_date": check_out,
        }
    )
    found, (road, _), (hires, _) = await asyncio.gather(
        engine.stays(query),
        find_road(engine, here),
        find_hires(engine, here, [flight] if flight else []),
    )
    stay = typical(found.offers)
    # A place that nobody can reach by car, or not today.
    if stay is None or (trip.by_road and road is None):
        return None
    known = {"name": name, "city": place.city, "country": place.country}
    known["cautions"] = stay_cautions(stay, (trip.adults or 2) + len(trip.children_ages))
    if flight is None:
        days = {"departure": check_in, "back": check_out}
        return Idea(**known, **days, **_by_car(road), stay_price=stay.total_price)
    return Idea(
        **known,
        departure=flight.outbound[0].departure.date(),
        back=flight.inbound[0].departure.date(),
        from_airport=flight.outbound[0].from_airport,
        stops=max(len(flight.outbound), len(flight.inbound)) - 1,
        flight_price=flight.total_price,
        hire_price=hires[0].total_price if hires else None,
        hire_missing=trip.rents_car and not hires,
        stay_price=stay.total_price,
    )


def _by_car(road: RoadOffer | None) -> dict[str, Any]:
    if road is None:
        return {}
    there = road.legs[0]
    return {
        "road_price": road.total_price - (road.hire_price or 0),
        "road_km": there.km,
        "road_minutes": there.minutes,
        "hire_price": road.hire_price,
        "camper": road.vehicle == "camper",
    }


def typical(stays: list[StayOffer]) -> StayOffer | None:
    """The cheapest one that many guests rated well, close to the later sensible variant. A hostel
    or a mere stop for a camper only when there is nothing else."""
    # Nobody rates campsites here, and the nearest open one comes first.
    known = [s for s in stays if s.stay_type == "campsite" or (s.reviews or 0) >= MIN_REVIEWS]
    return min(known, key=lambda s: (is_shared(s), s.stopover, s.total_price), default=None)


async def _answers[T](tasks: Iterable[Awaitable[T]]) -> list[T | None]:
    """None for each that failed or was too slow. One failed city must not hide the others."""
    answers = await asyncio.gather(
        *(asyncio.wait_for(task, PATIENCE) for task in tasks), return_exceptions=True
    )
    failures = [a for a in answers if isinstance(a, BaseException)]
    for failure in failures:
        if not isinstance(failure, ProviderError | TimeoutError):
            raise failure
    if failures and len(failures) == len(answers):
        raise ProviderError("Źródła cen nie odpowiadają") from failures[0]
    return [None if isinstance(a, BaseException) else a for a in answers]
