import asyncio
import json
import re
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from itertools import batched
from typing import Any

from app.search.breaker import Breaker
from app.search.cache import TimedCache
from app.search.providers.base import ProviderError, ToolCaller
from app.search.schemas import FlightOffer, FlightQuery, Segment
from app.search.tickets import pair_ways

NAME = "skiplagged"
SELLER = "Skiplagged"
TOOL = "sk_flights_search"
CALENDAR = "sk_flex_departure_calendar"
# One answer covers this many days before and after the day in the question.
CALENDAR_REACH = 30
CENT = Decimal("0.01")
# The server takes at most three airports on each side of one question.
AIRPORTS_AT_ONCE = 3
MAX_FLIGHTS = 30
KEEP_SECONDS = 15 * 60
# The calendar holds fares from the last days, so it does not change every minute.
KEEP_CALENDAR = 6 * 3600
# It usually needs 3-9 seconds. Waiting longer would hold up the whole search.
WAIT_SECONDS = 15
# More questions at once and the server says "busy, try again in 2 seconds".
AT_ONCE = 4
# Seconds between the starts of two questions. A dozen at the same moment got "429, wait 30 s".
GAP = 0.3
FAILURES = 2
BREAK_SECONDS = 30
LONGEST_BREAK = 5 * 60
TRIES = 5
BUSY = re.compile(r"busy.*?try again in (\d) second", re.IGNORECASE | re.DOTALL)


class SkiplaggedFlights:
    """Direct flights with prices like in Google Flights, without a key or a monthly limit.

    Only direct ones, because the data of a flight with a change lacks the hours of the change, so
    a night at an airport would stay hidden. The prices are converted from dollars, so they are
    approximate, and they never include bags.

    Skiplagged is known for "hidden city" tickets, where you leave the plane at the change and drop
    the rest. Airlines forbid that and cancel the way back, so such offers are refused twice: in
    the question and in the answer.
    """

    name = NAME

    def __init__(self, call: ToolCaller, wait_seconds: float = WAIT_SECONDS) -> None:
        self._call = call
        self._wait = wait_seconds
        self._cache = {TOOL: TimedCache(KEEP_SECONDS), CALENDAR: TimedCache(KEEP_CALENDAR)}
        self._turns = asyncio.Semaphore(AT_ONCE)
        self._gap = asyncio.Lock()
        self._breaker = Breaker(SELLER, FAILURES, BREAK_SECONDS, LONGEST_BREAK)

    async def search(
        self, query: FlightQuery, origins: list[str], destinations: list[str]
    ) -> list[FlightOffer]:
        """Direct flights on the exact dates. A return trip is two one-way tickets."""
        ways = [self._one_way(query, origins, destinations, query.departure_date)]
        if query.return_date:
            ways.append(self._one_way(query, destinations, origins, query.return_date))
        try:
            async with asyncio.timeout(self._wait):
                there, *back = await asyncio.gather(*ways)
        except TimeoutError:
            raise ProviderError("Skiplagged nie odpowiada na czas") from None
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise ProviderError("Skiplagged zmienił format odpowiedzi") from error
        return pair_ways(there, back[0]) if back else there

    async def cheapest_days(
        self,
        query: FlightQuery,
        origins: list[str],
        destinations: list[str],
        first: date,
        last: date,
    ) -> dict[date, float]:
        """The lowest fare of each day, one way, from the calendar.

        Fares seen lately, with any number of changes and without bags, so they are good only for
        choosing the days. Small routes have gaps.
        """
        middles = [first + timedelta(days=CALENDAR_REACH)]
        while middles[-1] + timedelta(days=CALENDAR_REACH) < last:
            middles.append(middles[-1] + timedelta(days=2 * CALENDAR_REACH + 1))
        questions = [
            {
                "origin": start,
                "destination": end,
                "departureDate": middle.isoformat(),
                "adults": query.adults,
                "children": query.children,
                "currency": query.currency,
            }
            for start in origins
            for end in destinations
            for middle in middles
        ]
        days: dict[date, float] = {}
        try:
            async with asyncio.timeout(self._wait):
                answers = await asyncio.gather(*(self._ask(q, CALENDAR) for q in questions))
            for _, data in answers:
                for point in data["chart"]["points"]:
                    day, price = date.fromisoformat(point["departure"]), float(point["price"])
                    if first <= day <= last:
                        days[day] = min(days.get(day, price), price)
        except TimeoutError:
            raise ProviderError("Skiplagged nie odpowiada na czas") from None
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise ProviderError("Skiplagged zmienił format kalendarza") from error
        return days

    async def _one_way(
        self, query: FlightQuery, origins: list[str], destinations: list[str], day: date
    ) -> list[FlightOffer]:
        questions = [
            build_arguments(query, start, end, day)
            for start in batched(origins, AIRPORTS_AT_ONCE, strict=False)
            for end in batched(destinations, AIRPORTS_AT_ONCE, strict=False)
        ]
        answers = await asyncio.gather(*(self._ask(q, TOOL) for q in questions))
        if not all(isinstance(data.get("flights"), list) for _, data in answers):
            raise ProviderError("Skiplagged zwraca nieczytelną odpowiedź")
        return [
            parse(item, query, checked_at)
            for checked_at, data in answers
            for item in data["flights"]
            if is_plain_direct(item, origins, destinations)
        ]

    async def _ask(self, arguments: dict[str, Any], tool: str) -> tuple[datetime, dict[str, Any]]:
        key = json.dumps(arguments, sort_keys=True)
        async with self._turns:
            # After the wait, because routes compared at the same moment share many questions.
            if saved := self._cache[tool].get(key):
                return saved
            async with self._gap:
                self._breaker.check()
                await asyncio.sleep(GAP)
            try:
                data = await self._call_patiently(tool, arguments)
            except ProviderError as error:
                self._breaker.failed(error)
                raise
        self._breaker.worked()
        return self._cache[tool].put(key, data), data

    async def _call_patiently(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        for _ in range(TRIES - 1):
            try:
                return await self._call(tool, arguments)
            except ProviderError as error:
                if not (busy := BUSY.search(str(error))):
                    raise
                await asyncio.sleep(int(busy[1]))
        return await self._call(tool, arguments)


def build_arguments(
    query: FlightQuery, origins: Iterable[str], destinations: Iterable[str], day: date
) -> dict[str, Any]:
    origin, *more_origins = origins
    destination, *more_destinations = destinations
    return {
        "origin": origin,
        "additionalOrigins": more_origins,
        "destination": destination,
        "additionalDestinations": more_destinations,
        "departureDate": day.isoformat(),
        "adults": query.adults,
        "children": query.children,
        "currency": query.currency,
        "sort": "price",
        "maxStops": "none",
        "includeHiddenCity": False,
        "limit": MAX_FLIGHTS,
    }


def is_plain_direct(item: dict[str, Any], origins: list[str], destinations: list[str]) -> bool:
    """An ordinary direct flight between the airports we asked about."""
    kinds = set(item.get("attributes") or [])
    return (
        {"standard", "nonstop"} <= kinds
        and not any("hidden" in kind for kind in kinds)
        and item.get("layovers") == 0
        and item["departure"]["airport"] in origins
        and item["arrival"]["airport"] in destinations
        and _flight_number(item) is not None
        and bool((item.get("price") or {}).get("amount"))
    )


def parse(item: dict[str, Any], query: FlightQuery, checked_at: datetime) -> FlightOffer:
    price = item["price"]
    if price["currency"] != query.currency:
        raise ProviderError(
            f"Skiplagged podaje ceny w {price['currency']}, a nie w {query.currency}"
        )
    start, end = (datetime.fromisoformat(item[way]["dateTime"]) for way in ("departure", "arrival"))
    segment = Segment(
        carrier=item["airlines"],
        flight_number=_flight_number(item),
        from_airport=item["departure"]["airport"],
        to_airport=item["arrival"]["airport"],
        # Like in the other sources: local time at the airport, without the offset.
        departure=start.replace(tzinfo=None),
        arrival=end.replace(tzinfo=None),
    )
    return FlightOffer(
        provider=NAME,
        seller=SELLER,
        total_price=Decimal(str(price["amount"])).quantize(CENT, ROUND_HALF_UP),
        currency=query.currency,
        url=item["deepLink"],
        checked_at=checked_at,
        outbound=[segment],
        outbound_minutes=int((end - start).total_seconds() // 60),
    )


def _flight_number(item: dict[str, Any]) -> str | None:
    """The number is only in the id: "WAW,WMI-BCN-2027-05-08-trip=FR4083"."""
    found = re.search(r"trip=([A-Z0-9]{2}\d{1,4})$", item.get("id") or "")
    return found[1] if found else None
