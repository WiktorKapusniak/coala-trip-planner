"""Links to the airline's own site, where the same flight is sometimes cheaper.

Low-cost airlines do not allow automated price checks, so we only prepare the search for the user.
The addresses are not documented by the airlines. If one stops working, change it here.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlencode

from pydantic import BaseModel

from app.search.schemas import FlightOffer, Segment


class AirlineLink(BaseModel):
    airline: str
    route: str
    url: str


@dataclass(frozen=True)
class Trip:
    origin: str
    destination: str
    there: date
    back: date | None
    adults: int
    children_ages: tuple[int, ...]

    def count(self, youngest: int, oldest: int) -> int:
        return sum(youngest <= age <= oldest for age in self.children_ages)


def _ryanair(trip: Trip) -> str:
    params = {
        "adults": trip.adults + trip.count(16, 17),
        "teens": trip.count(12, 15),
        "children": trip.count(2, 11),
        "infants": trip.count(0, 1),
        "dateOut": trip.there,
        "dateIn": trip.back or "",
        "isReturn": str(trip.back is not None).lower(),
        "originIata": trip.origin,
        "destinationIata": trip.destination,
    }
    return f"https://www.ryanair.com/pl/pl/trip/flights/select?{urlencode(params)}"


def _wizz(trip: Trip) -> str:
    adults = trip.adults + trip.count(14, 17)
    people = f"{adults}/{trip.count(2, 13)}/{trip.count(0, 1)}"
    return (
        "https://www.wizzair.com/pl-pl/booking/select-flight/"
        f"{trip.origin}/{trip.destination}/{trip.there}/{trip.back or 'null'}/{people}/null"
    )


SITES: dict[str, tuple[str, Callable[[Trip], str]]] = {
    "FR": ("Ryanair", _ryanair),
    "RK": ("Ryanair", _ryanair),
    "W6": ("Wizz Air", _wizz),
    "W4": ("Wizz Air", _wizz),
    "W9": ("Wizz Air", _wizz),
}


def airline_links(flight: FlightOffer, adults: int, children_ages: list[int]) -> list[AirlineLink]:
    ages = tuple(children_ages)

    def link(segment: Segment, back: date | None) -> AirlineLink:
        name, build = SITES[_code(segment)]
        start, end = segment.from_airport, segment.to_airport
        trip = Trip(start, end, segment.departure.date(), back, adults, ages)
        route = f"{start}–{end}" + ("–" + start if back else "")
        return AirlineLink(airline=name, route=route, url=build(trip))

    if _simple_return(flight):
        return [link(flight.outbound[0], flight.inbound[0].departure.date())]
    segments = [*flight.outbound, *flight.inbound]
    return [link(s, None) for s in segments if _code(s) in SITES]


def _simple_return(flight: FlightOffer) -> bool:
    """One airline there and back between the same two airports: a single search is enough."""
    if len(flight.outbound) != 1 or len(flight.inbound) != 1:
        return False
    there, back = flight.outbound[0], flight.inbound[0]
    names = {SITES.get(_code(s), (None,))[0] for s in (there, back)}
    same_route = (there.from_airport, there.to_airport) == (back.to_airport, back.from_airport)
    return len(names) == 1 and None not in names and same_route


def _code(segment: Segment) -> str:
    return segment.flight_number[:2]
