import asyncio
import json
import logging
import random
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.search.airports import is_near
from app.search.breaker import Breaker
from app.search.cache import TimedCache
from app.search.places import Place
from app.search.providers.base import ProviderError, ToolCaller
from app.search.schemas import CityFlight, FlightOffer, FlightQuery, Segment, shifted
from app.search.tickets import pair_ways

NAME = "kiwi"
CENT = Decimal("0.01")
# Seconds before the second and the third try.
PAUSES = (1, 3)
# 80 questions at the same moment were all refused, and then Kiwi blocked the whole address. With
# six at once it still refused some.
AT_ONCE = 3
KEEP_SECONDS = 10 * 60
# Without a night at an airport and a ride to another one.
EASY = {"allow_overnight_stopovers": False, "allow_diff_airport_connection": False}
# After this many failures in a row nobody asks for a while.
FAILURES = 3
BREAK_SECONDS = 60
LONGEST_BREAK = 15 * 60

log = logging.getLogger(__name__)

# When it came and what it says.
type Answer = tuple[datetime, dict[str, Any]]


class KiwiFlights:
    name = NAME

    def __init__(self, call: ToolCaller) -> None:
        self._call = call
        # Routes compared at the same moment often start or end with the same flight.
        self._running: dict[str, asyncio.Task[Answer]] = {}
        self._cache = TimedCache(KEEP_SECONDS)
        self._turns = asyncio.Semaphore(AT_ONCE)
        self._breaker = Breaker("Kiwi", FAILURES, BREAK_SECONDS, LONGEST_BREAK)

    async def _ask(self, arguments: dict[str, Any]) -> Answer:
        """One question for everybody who asks the same within a few minutes."""
        key = json.dumps(arguments, sort_keys=True)
        if saved := self._cache.get(key):
            return saved
        if key not in self._running:
            task = self._running[key] = asyncio.create_task(self._ask_in_turn(key, arguments))
            task.add_done_callback(lambda _: self._running.pop(key, None))
        # One search that gives up must not take the answer away from the others.
        return await asyncio.shield(self._running[key])

    async def _ask_in_turn(self, key: str, arguments: dict[str, Any]) -> Answer:
        async with self._turns:
            # Checked after the wait: the questions before this one may have failed.
            self._breaker.check()
            try:
                data = await self._ask_again(arguments)
            except ProviderError as error:
                self._breaker.failed(error)
                raise
        self._breaker.worked()
        return self._cache.put(key, data), data

    async def _ask_again(self, arguments: dict[str, Any]) -> dict[str, Any]:
        """Kiwi sometimes refuses a whole series of good questions for a second or two."""
        way = f"{arguments['flyFrom']} - {arguments['flyTo']}"
        for pause in (*PAUSES, None):
            data = await self._call("search-flight", arguments)
            if not (error := data.get("error")):
                return data
            log.warning("Kiwi refused %s: %s", way, error)
            if pause is not None:
                # Not all at once again.
                await asyncio.sleep(pause * random.uniform(1, 1.5))
        raise ProviderError(f"Kiwi: {error}")

    async def search(
        self, query: FlightQuery, origin: Place, destination: Place
    ) -> tuple[list[FlightOffer], list[str]]:
        checked_at, data = await self._ask(build_arguments(query, origin, destination))
        items = data.get("itineraries") or []
        right = [i for i in items if goes_between(i, origin, destination)]
        warnings = []
        if len(right) < len(items):
            warnings.append(
                f"Kiwi pomyliło miasta na trasie {origin.name}–{destination.name}; "
                f"odrzucone oferty: {len(items) - len(right)}"
            )
        offers = [parse(item, query, checked_at) for item in right if comes_back(item)]
        return [o for o in offers if _in_time(o, query)], warnings

    async def search_separately(
        self, query: FlightQuery, origin: Place, destination: Place
    ) -> list[FlightOffer]:
        """A return trip on the exact dates as two one-way tickets.

        Kiwi answers with only the 15 cheapest return trips, so good pairs are often missing.
        """
        if query.return_date is None:
            return []
        one_way = {"return_date": None, "flex_days": 0, "nights_tolerance": 0}
        there = query.model_copy(update=one_way)
        back = there.model_copy(update={"departure_date": query.return_date})
        answers = await asyncio.gather(
            self._ask(build_arguments(there, origin, destination)),
            self._ask(build_arguments(back, destination, origin)),
        )
        # Home and back between the same two cities, see comes_back.
        ways: dict[tuple[str, str], tuple[list[FlightOffer], list[FlightOffer]]] = {}
        for way, (checked_at, data) in enumerate(answers):
            start, end = (destination, origin) if way else (origin, destination)
            for item in data.get("itineraries") or []:
                if goes_between(item, start, end):
                    segments = item["outbound"]["segments"]
                    cities = segments[0]["fromCity"], segments[-1]["toCity"]
                    key = cities[::-1] if way else cities
                    ways.setdefault(key, ([], []))[way].append(parse(item, query, checked_at))
        return [pair for there_and_back in ways.values() for pair in pair_ways(*there_and_back)]

    async def explore(self, query: FlightQuery, origin: Place, area: str) -> list[CityFlight]:
        """The cheapest easy flight to each city of a country, an island or a continent."""
        arguments = build_arguments(query, origin, Place(name=area)) | {
            **EASY,
            "one_for_city": True,
            "locale": "en",
        }
        items = []
        # Far places have no flights with one stop, so ask again without this condition.
        for limit in [{"max_sector_stopovers": 1}, {}] if query.max_stops is None else [{}]:
            checked_at, data = await self._ask(arguments | limit)
            if items := [i for i in data.get("itineraries") or [] if comes_back(i)]:
                break
        return _city_flights(items, query, checked_at)

    async def fares(
        self, query: FlightQuery, origin: Place, destination: Place
    ) -> list[CityFlight]:
        """The cheapest easy flights with the cities on both ends, from one question. It may be
        about months, or about a circle instead of a city, see `around`."""
        arguments = build_arguments(query, origin, destination) | EASY | {"locale": "en"}
        checked_at, data = await self._ask(arguments)
        items = data.get("itineraries") or []
        right = [i for i in items if goes_between(i, origin, destination) and comes_back(i)]
        return _city_flights(right, query, checked_at)


def around(place: Place, km: int) -> Place:
    """Every airport at most so far from here. Kiwi reads such a name. The place has no
    coordinates, so nobody takes its airports for the wrong ones."""
    return Place(name=f"{place.latitude:.2f}-{place.longitude:.2f}-{km}km")


def _city_flights(
    items: list[dict[str, Any]], query: FlightQuery, checked_at: datetime
) -> list[CityFlight]:
    flights = []
    for item in items:
        first, last = item["outbound"]["segments"][0], item["outbound"]["segments"][-1]
        found = CityFlight(
            city=last["toCity"],
            country=last["toCountry"],
            from_city=first["fromCity"],
            from_country=first["fromCountry"],
            flight=parse(item, query, checked_at),
        )
        if _in_time(found.flight, query):
            flights.append(found)
    return flights


def build_arguments(query: FlightQuery, origin: Place, destination: Place) -> dict[str, Any]:
    earliest, latest = query.earliest or date.min, query.latest or date.max
    first_departure = max(shifted(query.departure_date, -query.flex_days), earliest)
    last_departure = min(shifted(query.departure_date, query.flex_days), latest)
    arguments: dict[str, Any] = {
        "flyFrom": origin.name,
        "flyTo": destination.name,
        "departureDate": f"{first_departure:%d/%m/%Y}",
        "departureDateTo": f"{last_departure:%d/%m/%Y}",
        "adults": query.adults,
        "children": query.children,
        "currency": query.currency,
        # The link opens in this language, but the names of cities come in it too.
        "locale": "pl",
        "sort": "price",
    }
    if query.return_date and query.nights:
        spread = query.flex_days + query.nights_tolerance
        first_return = max(shifted(query.return_date, -spread), shifted(query.departure_date, 0))
        arguments |= {
            "returnDate": f"{first_return:%d/%m/%Y}",
            "returnDateTo": f"{min(shifted(query.return_date, spread), latest):%d/%m/%Y}",
        }
        if spread:
            # Counted from landing, so an overnight flight on the exact dates would not fit.
            arguments |= {
                "nights_in_dst_from": max(1, query.nights - query.nights_tolerance),
                "nights_in_dst_to": query.nights + query.nights_tolerance,
            }
    if query.start_weekdays and query.flex_days:
        # Kiwi counts from Sunday, which is 0.
        arguments["fly_days"] = ",".join(str((day + 1) % 7) for day in query.start_weekdays)
    if query.cabin_bags:
        arguments["adults_hand_bags"] = spread_bags(query.cabin_bags, query.adults)
    if query.checked_bags:
        arguments["adults_hold_bags"] = spread_bags(query.checked_bags, query.adults)
    if query.max_stops is not None:
        arguments["max_sector_stopovers"] = query.max_stops
    return arguments


def spread_bags(bags: int, adults: int) -> list[int]:
    """3 bags for 2 adults -> [2, 1]."""
    return [bags // adults + (1 if i < bags % adults else 0) for i in range(adults)]


def goes_between(item: dict[str, Any], origin: Place, destination: Place) -> bool:
    segments = item["outbound"]["segments"]
    return is_near(segments[0]["from"], origin) and is_near(segments[-1]["to"], destination)


def comes_back(item: dict[str, Any]) -> bool:
    """Kiwi may fly to Oslo and return from Vilnius, which is useless with one hotel."""
    if not item.get("inbound"):
        return True
    there, back = item["outbound"]["segments"], item["inbound"]["segments"]
    return (there[0]["fromCity"], there[-1]["toCity"]) == (back[-1]["toCity"], back[0]["fromCity"])


def parse(item: dict[str, Any], query: FlightQuery, checked_at: datetime) -> FlightOffer:
    bags = item.get("baggage") or {}
    return FlightOffer(
        provider=NAME,
        seller="Kiwi.com",
        total_price=Decimal(str(item["price"])).quantize(CENT, ROUND_HALF_UP),
        currency=query.currency,
        url=item["bookingUrl"],
        checked_at=checked_at,
        outbound=_segments(item["outbound"]),
        inbound=_segments(item["inbound"]) if item.get("inbound") else [],
        outbound_minutes=_minutes(item["outbound"]),
        inbound_minutes=_minutes(item.get("inbound")),
        cabin_bags=bags.get("cabinBag", 0),
        checked_bags=bags.get("checkedBag", 0),
    )


def _in_time(offer: FlightOffer, query: FlightQuery) -> bool:
    back = offer.inbound[0].departure.date() if offer.inbound else None
    return query.allows(offer.outbound[0].departure.date(), back)


def _minutes(leg: dict[str, Any] | None) -> int | None:
    seconds = (leg or {}).get("durationSeconds")
    return seconds // 60 if seconds else None


def _segments(leg: dict[str, Any]) -> list[Segment]:
    return [
        Segment(
            carrier=s["carrierName"],
            flight_number=s["flightNumber"].replace(" ", ""),
            from_airport=s["from"],
            to_airport=s["to"],
            departure=s["departureTime"],
            arrival=s["arrivalTime"],
        )
        for s in leg["segments"]
    ]
