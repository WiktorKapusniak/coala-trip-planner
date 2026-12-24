"""Rough prices of many destinations at once. Plain code, no language model and no SerpApi."""

import asyncio
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime
from decimal import Decimal
from itertools import chain, zip_longest

from pydantic import BaseModel, Field, computed_field

from app.agent.state import TripBrief
from app.search.engine import SearchEngine
from app.search.providers.base import ProviderError
from app.search.schemas import CityFlight, StayOffer

# Pricing the stays in one city takes about ten seconds, all cities at the same time.
MAX_CITIES = 8
# A few more, because some of them will turn out to be rejected or unknown.
MAX_CANDIDATES = 14
RATING = "8.0"
MIN_REVIEWS = 50
# A slow source must not hold back the answer: the rest is enough to choose from.
PATIENCE = 20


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
    stay_price: Decimal
    # What the card showed before the trip note changed.
    old_price: Decimal | None = None
    checked_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @computed_field
    @property
    def total_price(self) -> Decimal:
        return self.stay_price + (self.flight_price or 0)


async def explore(
    engine: SearchEngine, trip: TripBrief, areas: list[Area], report: Callable[[str], None]
) -> list[Idea]:
    """`trip` has everything but the destination. Raises ProviderError when all sources fail."""
    if trip.transport == "plane":
        report("Sprawdzam, dokąd są dobre loty")
        found = await _all_that_worked(_flights(engine, trip, area) for area in areas)
        # The best of every area first, then the second best, so one area cannot fill the list.
        flights = [f for f in chain(*zip_longest(*found)) if f]
        places = list({(f.city, f.country): f for f in reversed(flights)}.values())[::-1]
    else:
        places = [CityFlight(city=a.name, country=a.country, flight=None) for a in areas]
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
    if not named:
        return []
    report("Szacuję ceny noclegów")
    ideas = await _all_that_worked(
        _with_stay(engine, trip, name, place) for name, place in named[:MAX_CITIES]
    )
    return sorted(filter(None, ideas), key=lambda idea: idea.total_price)


async def recheck(
    engine: SearchEngine, trip: TripBrief, ideas: list[Idea], report: Callable[[str], None]
) -> list[Idea]:
    """The same places for a changed trip note, such as another airport or one more person."""
    report("Przeliczam miejsca, które już widzisz")
    found = await _all_that_worked(_again(engine, trip, idea) for idea in ideas)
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
    stay = _typical((await engine.stays(query)).offers)
    if stay is None:
        return None
    known = {"name": name, "city": place.city, "country": place.country}
    if flight is None:
        return Idea(**known, departure=check_in, back=check_out, stay_price=stay.total_price)
    return Idea(
        **known,
        departure=flight.outbound[0].departure.date(),
        back=flight.inbound[0].departure.date(),
        from_airport=flight.outbound[0].from_airport,
        stops=max(len(flight.outbound), len(flight.inbound)) - 1,
        flight_price=flight.total_price,
        stay_price=stay.total_price,
    )


def _typical(stays: list[StayOffer]) -> StayOffer | None:
    """The cheapest one that many guests rated well, close to the later sensible variant."""
    known = [s for s in stays if (s.reviews or 0) >= MIN_REVIEWS]
    return min(known, key=lambda s: s.total_price, default=None)


async def _all_that_worked[T](tasks: Iterable) -> list[T]:
    """One failed city must not hide the others."""
    answers = await asyncio.gather(
        *(asyncio.wait_for(task, PATIENCE) for task in tasks), return_exceptions=True
    )
    failures = [a for a in answers if isinstance(a, BaseException)]
    for failure in failures:
        if not isinstance(failure, ProviderError | TimeoutError):
            raise failure
    if failures and len(failures) == len(answers):
        raise ProviderError("Źródła cen nie odpowiadają") from failures[0]
    return [a for a in answers if not isinstance(a, BaseException)]
