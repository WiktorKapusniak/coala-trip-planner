"""The way in their own car, from home to every stop and back home, or in a hired one between the
stops, with what it costs."""

import logging
import math
from datetime import datetime, time, timedelta

from app.agent.state import TripBrief
from app.search.engine import SearchEngine
from app.search.providers.base import ProviderError
from app.search.schemas import RideOffer, RoadOffer, RoadQuery

# When they set off, and when it is still good to be back.
LEAVE, HOME_BY = time(7), time(22)
# A break of a quarter of an hour after every two hours.
WITH_BREAKS = 1.125
NO_ROAD = "Nie udało się policzyć kosztu drogi autem, więc suma go nie zawiera"

log = logging.getLogger(__name__)


def road_query(trip: TripBrief) -> RoadQuery:
    """`trip` has exact days and a home."""
    days = [trip.departure_date]
    for stop in trip.route[:-1]:
        days.append(days[-1] + timedelta(days=stop.nights))
    if trip.rents_car:
        # Nobody knows what the hired one burns, so it is an average car.
        return RoadQuery(stops=[stop.city for stop in trip.route], days=days[1:])
    car = trip.car_or_usual
    return RoadQuery(
        home=trip.origins[0],
        stops=[stop.city for stop in trip.route] or [trip.destination],
        days=[*days, trip.return_date],
        fuel=car.fuel,
        consumption=car.litres,
    )


async def find_road(engine: SearchEngine, trip: TripBrief) -> tuple[RoadOffer | None, list[str]]:
    """Nothing without a car, or with a hired one in a single place: nobody knows where they will
    drive. A silent source is a warning: the stays are still worth showing."""
    if trip.transport != "car" and not (trip.rents_car and trip.route):
        return None, []
    try:
        return await engine.road(road_query(trip)), []
    except ProviderError as error:
        log.warning("The cost of a road is not known: %r", error)
        return None, [NO_ROAD]


def rides_on(road: RoadOffer) -> list[list[RideOffer]]:
    """The parts of the road between the stops, in the same shape as other rides of a route."""
    return [
        [
            RideOffer(
                provider=road.provider,
                seller="",
                total_price=0,
                in_road=True,
                currency=road.currency,
                url=road.url,
                checked_at=road.checked_at,
                mode="car",
                start=leg.start,
                end=leg.end,
                day=leg.day,
                minutes=leg.minutes,
                road_km=leg.km,
            )
        ]
        for leg in (road.legs[1:-1] if road.from_home else road.legs)
    ]


def time_there(road: RoadOffer) -> tuple[datetime, datetime]:
    """From home: when they reach the first stop and when they have to leave the last one. To a
    quarter of an hour: nobody knows it better. A very long drive takes the whole day."""
    first, last = road.legs[0], road.legs[-1]
    midnight, evening = (
        datetime.combine(leg.day, t) for leg, t in ((last, time()), (first, time(23, 59)))
    )
    there = datetime.combine(first.day, LEAVE) + _with_breaks(first.minutes)
    back = datetime.combine(last.day, HOME_BY) - _with_breaks(last.minutes)
    return min(there, evening), max(back, midnight)


def _with_breaks(minutes: int) -> timedelta:
    return timedelta(minutes=math.ceil(minutes * WITH_BREAKS / 15) * 15)
