"""A car hired at the airport where they land and given back where they fly home from."""

import asyncio
import logging
import math
from collections.abc import Iterable
from datetime import datetime, time, timedelta

from app.agent.state import TripBrief
from app.search.engine import SearchEngine
from app.search.providers.base import ProviderError
from app.search.schemas import FlightOffer, HireOffer, HireQuery, RoadOffer

# From the landing to the desk of the hire company, and from the desk to the flight home.
LANDED, BEFORE_FLIGHT = timedelta(minutes=45), timedelta(hours=2)
# The source is slow, and flights at other hours seldom change the price.
ASKED = 6
# Trips around the places where they stop.
KM_A_DAY = 50
NO_HIRE = "Suma nie zawiera wynajmu auta, jego cenę sprawdź w wypożyczalni"
NO_CARS = "Nie widać aut do wynajęcia na te dni, więc suma wynajmu nie zawiera"

log = logging.getLogger(__name__)


def hours_of(flight: FlightOffer) -> tuple[datetime, datetime]:
    """When they take the car and when they give it back, to a full hour: flights at close hours
    share an answer then."""
    landed, leaving = flight.outbound[-1].arrival + LANDED, flight.inbound[0].departure
    start = datetime.combine(landed.date(), time()) + timedelta(
        hours=math.ceil((landed.hour * 60 + landed.minute) / 60)
    )
    return start, (leaving - BEFORE_FLIGHT).replace(minute=0, second=0, microsecond=0)


def hire_query(
    flight: FlightOffer, trip: TripBrief, road: RoadOffer | None = None
) -> HireQuery | None:
    """None when there is no time for a car between the flights."""
    if not flight.inbound:
        return None
    start, end = hours_of(flight)
    if end <= start:
        return None
    return HireQuery(
        pickup=flight.outbound[-1].to_airport,
        dropoff=flight.inbound[0].from_airport,
        start=start,
        end=end,
        people=(trip.adults or 1) + len(trip.children_ages),
        automatic=trip.hired_car == "automatic",
        km=road.km + KM_A_DAY * ((end - start).days + 1) if road else None,
    )


async def find_hires(
    engine: SearchEngine,
    trip: TripBrief,
    flights: Iterable[FlightOffer],
    road: RoadOffer | None = None,
) -> tuple[list[HireOffer], list[str]]:
    """A car for the hours of these flights, the cheapest flights first, and warnings. A silent
    source is a warning: the flights and the stays are still worth showing."""
    if not trip.rents_car:
        return [], []
    by_price = sorted(flights, key=lambda f: f.total_price)
    asked = {q.model_dump_json(): q for f in by_price if (q := hire_query(f, trip, road))}
    answers = await asyncio.gather(
        *(engine.hire(query) for query in list(asked.values())[:ASKED]), return_exceptions=True
    )
    for answer in answers:
        if isinstance(answer, ProviderError):
            log.warning("The price of a hired car is not known: %r", answer)
        elif isinstance(answer, BaseException):
            raise answer
    found = [answer for answer in answers if isinstance(answer, HireOffer)]
    if found:
        return found, []
    silent = any(isinstance(answer, ProviderError) for answer in answers)
    return [], [NO_HIRE if silent else NO_CARS]


def hire_for(flight: FlightOffer | None, hires: Iterable[HireOffer]) -> HireOffer | None:
    """The car for the hours of this flight."""
    if flight is None or not flight.inbound:
        return None
    ends = flight.outbound[-1].to_airport, flight.inbound[0].from_airport
    return next(
        (
            hire
            for hire in hires
            if (hire.pickup, hire.dropoff) == ends and (hire.start, hire.end) == hours_of(flight)
        ),
        None,
    )
