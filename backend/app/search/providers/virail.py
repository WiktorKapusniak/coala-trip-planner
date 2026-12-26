"""Tickets for buses and some trains. Free and without a key, but only the ten cheapest on a day,
so trains are often missing, and the server allows few questions."""

import asyncio
import time
from datetime import datetime
from decimal import Decimal
from typing import Any

from app.search.airports import distance_km
from app.search.cache import TimedCache
from app.search.places import Place
from app.search.providers.base import ProviderError, ToolCaller
from app.search.providers.nbp import Rates
from app.search.schemas import RideMode, RideOffer, RideQuery

NAME = "virail"
KEEP_SECONDS = 3 * 3600
WAIT_SECONDS = 20
# After "too many questions" the server stays silent for up to an hour, and one that is down does
# not come back in a minute either.
REST_SECONDS = 15 * 60
AT_ONCE = 2
CENT = Decimal("0.01")


class Virail:
    name = NAME

    def __init__(self, call: ToolCaller, rates: Rates) -> None:
        self._call, self._rates = call, rates
        self._cache = TimedCache(KEEP_SECONDS)
        self._turns = asyncio.Semaphore(AT_ONCE)
        self._silent_until = 0.0

    async def search(self, query: RideQuery, start: Place, end: Place) -> list[RideOffer]:
        key = (start.name, end.name, query.day, query.people)
        if saved := self._cache.get(key):
            return saved[1]
        question = {
            "departure": start.name,
            "arrival": end.name,
            "date": query.day.isoformat(),
            "adults": query.people,
            "currency": "EUR",
        }
        async with self._turns:
            if time.monotonic() < self._silent_until:
                raise ProviderError("Virail nie odpowiadał przed chwilą")
            try:
                async with asyncio.timeout(WAIT_SECONDS):
                    data = await self._call("search_transport", question)
            except TimeoutError as error:
                self._rest()
                raise ProviderError("Virail nie odpowiada") from error
            except ProviderError as error:
                if "nieczytelną" in str(error):  # It writes "no connections" as plain text.
                    self._cache.put(key, [])
                    return []
                self._rest()
                raise
        offers = []
        for trip in data.get("trips") or []:
            rate = await self._rates.in_pln(trip["currency"])
            if offer := parse(trip, query, rate, distance(start, end)):
                offers.append(offer)
        self._cache.put(key, offers)
        return offers

    def _rest(self) -> None:
        self._silent_until = time.monotonic() + REST_SECONDS


def distance(start: Place, end: Place) -> int | None:
    points = [(p.latitude, p.longitude) for p in (start, end)]
    if any(None in point for point in points):
        return None
    return round(distance_km(*points))


def parse(
    trip: dict[str, Any], query: RideQuery, rate: Decimal, km: int | None
) -> RideOffer | None:
    kinds = trip.get("transport") or []
    mode: RideMode | None = next((m for m in ("train", "bus") if m in kinds), None)
    if mode is None or not trip.get("price") or not trip.get("bookingUrl"):
        return None
    return RideOffer(
        provider=NAME,
        seller=trip["carrier"],
        total_price=(Decimal(str(trip["price"])) * rate).quantize(CENT),
        currency="PLN",
        url=trip["bookingUrl"],
        mode=mode,
        start=query.start,
        end=query.end,
        day=query.day,
        people=query.people,
        minutes=trip["durationMin"],
        km=km,
        departure=_local(trip["departureTime"]),
        arrival=_local(trip["arrivalTime"]),
        from_place=trip.get("departureName"),
        to_place=trip.get("arrivalName"),
        changes=trip.get("transfers"),
    )


def _local(text: str) -> datetime:
    """The hour on the clock at the station, as everywhere in the app."""
    return datetime.fromisoformat(text).replace(tzinfo=None)
