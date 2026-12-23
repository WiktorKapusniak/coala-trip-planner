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

# Pricing the stays in one city takes from one to nine seconds, all cities at the same time.
MAX_CITIES = 6
# A few more, because some of them will turn out to be rejected or unknown.
MAX_CANDIDATES = 12
RATING = "8.0"
MIN_REVIEWS = 50
# A slow source must not hold back the answer: the rest is enough to choose from.
PATIENCE = 20
LOW_PRICE = 150  # PLN for a person and a night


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
    departure: date
    back: date
    from_airport: str | None = None
    stops: int | None = None
    flight_price: Decimal | None = None
    stay_price: Decimal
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


async def _flights(engine: SearchEngine, trip: TripBrief, area: Area) -> list[CityFlight]:
    query = trip.model_copy(update={"destination": area.name}).flight_query()
    return await engine.explore(query, area.country)


async def _with_stay(
    engine: SearchEngine, trip: TripBrief, name: str, place: CityFlight
) -> Idea | None:
    flight = place.flight
    check_in, check_out = flight.dates if flight else (trip.departure_date, trip.return_date)
    query = trip.model_copy(update={"destination": name}).stay_query(check_in, check_out, RATING)
    # Trivago answers a question about any price in up to nine seconds, but about a low one in one.
    people = query.adults + len(query.children_ages)
    low = query.model_copy(update={"max_total": LOW_PRICE * people * query.nights})
    stay = _typical((await engine.stays(low)).offers) or _typical(
        (await engine.stays(query)).offers
    )
    if stay is None:
        return None
    if flight is None:
        return Idea(name=name, departure=check_in, back=check_out, stay_price=stay.total_price)
    return Idea(
        name=name,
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
