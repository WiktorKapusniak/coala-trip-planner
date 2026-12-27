"""Ways to get from one stop of a route to the next one, from every source at once."""

import asyncio
import logging
from collections.abc import Awaitable

from app.search.airports import airports_of
from app.search.places import Place, PlaceResolver
from app.search.providers.base import ProviderError
from app.search.providers.ferryhopper import Ferries
from app.search.providers.google_ways import GoogleWays, Way, page
from app.search.providers.kiwi import KiwiFlights
from app.search.providers.openvan import NAME as ROADS
from app.search.providers.openvan import OpenVan
from app.search.providers.virail import Virail, distance
from app.search.schemas import (
    USUAL_CONSUMPTION,
    FlightOffer,
    FlightQuery,
    RideOffer,
    RideQuery,
)

# Nobody flies shorter, and Kiwi then offers a flight through another country.
SHORTEST_FLIGHT = 150
# Further than this a flight with one change is still better than a day in a train.
LONG_WAY = 600
FERRY_WAY = 1500
# The ride to the airport, two hours there, and the ride to the town.
AIRPORT_TIME = 180
# Roads are longer than a straight line, and this is an average with towns and breaks.
ROAD = 1.3
ROAD_KMH = 75
PER_MODE = 4
# A slow source must not hold back the others.
PATIENCE = 25

log = logging.getLogger(__name__)


class RideSearch:
    def __init__(
        self,
        places: PlaceResolver,
        kiwi: KiwiFlights,
        ways: GoogleWays | None = None,
        tickets: Virail | None = None,
        ferries: Ferries | None = None,
        roads: OpenVan | None = None,
    ) -> None:
        self._places = places
        self._kiwi = kiwi
        self._ways = ways
        self._tickets = tickets
        self._ferries = ferries
        self._roads = roads

    async def search(
        self, query: RideQuery, quick: bool = False
    ) -> tuple[list[RideOffer], list[str]]:
        """The best few of each means of transport, the shortest first, and what could not be
        checked, in Polish.

        `quick` asks the source of bus and train tickets only when nothing else goes over land: it
        is slow and allows few questions, so it is not for routes that are still being compared.
        """
        start, end = await asyncio.gather(
            self._places.resolve(query.start), self._places.resolve(query.end)
        )
        silent: list[str] = []

        async def ask[T](what: str, question: Awaitable[list[T]]) -> list[T]:
            """One silent source is not the end: the others still show how to travel."""
            try:
                return await asyncio.wait_for(question, PATIENCE)
            except (ProviderError, TimeoutError) as error:
                log.warning("A source of rides failed: %r", error)
                silent.append(f"Nie udało się sprawdzić {what}: {query.start} – {query.end}")
                return []

        async def tickets() -> list[RideOffer]:
            if self._tickets is None:
                return []
            return await ask("autobusów i cen pociągów", self._tickets.search(query, start, end))

        async def nothing() -> list[RideOffer]:
            return []

        by_land, roads, flights, buses, ferries = await asyncio.gather(
            ask("pociągów", self._over_land(start, end)),
            ask("dróg", self._drive(start, end) if query.by_car else nothing()),
            ask("lotów", self._flights(query, start, end)),
            nothing() if quick else tickets(),
            ask("promów", self._sailings(query, start, end)),
        )
        if quick and not by_land:
            buses = await tickets()
        priced = [*flights, *buses, *ferries]
        offers = [o for mode in {o.mode for o in priced} for o in _best(priced, mode)]
        known = {o.mode for o in offers}
        offers += [
            _without_price(way, query, start, end)
            for way in (*by_land, *roads)
            if way.mode not in known
        ]
        if not offers or (query.by_car and not roads):
            offers += _guessed_road(query, start, end)
        return sorted(offers, key=lambda o: o.minutes), silent

    async def _over_land(self, start: Place, end: Place) -> list[Way]:
        return await self._ways.ways(start, end) if self._ways else []

    async def _drive(self, start: Place, end: Place) -> list[Way]:
        if self._roads is None:
            return []
        # The time is the same for every car.
        drive = await self._roads.drive(start, end, "petrol", USUAL_CONSUMPTION)
        return [Way(mode="car", minutes=drive.minutes)]

    async def _flights(self, query: RideQuery, start: Place, end: Place) -> list[RideOffer]:
        km = distance(start, end)
        if km is not None and km < SHORTEST_FLIGHT:
            return []
        # A town without an airport nearby is easier to reach over land than through a third city.
        if not (airports_of(start) and airports_of(end)):
            return []
        wanted = FlightQuery(
            origins=[query.start],
            destination=query.end,
            departure_date=query.day,
            adults=query.adults,
            children=query.children,
            max_stops=0,
        )
        found, _ = await self._kiwi.search(wanted, start, end)
        if not found and (km or 0) > LONG_WAY:
            one_stop = wanted.model_copy(update={"max_stops": 1})
            found, _ = await self._kiwi.search(one_stop, start, end)
        return [_as_ride(offer, query, km) for offer in found if not offer.tiring]

    async def _sailings(self, query: RideQuery, start: Place, end: Place) -> list[RideOffer]:
        if self._ferries is None or (distance(start, end) or 0) > FERRY_WAY:
            return []
        return await self._ferries.search(query, start, end)


def _best(offers: list[RideOffer], mode: str) -> list[RideOffer]:
    """The cheapest ones and the shortest one, because they are seldom the same."""
    same = sorted((o for o in offers if o.mode == mode), key=lambda o: o.total_price)
    shortest = min(same, key=lambda o: (o.minutes, o.total_price))
    picked = {o.id: o for o in [*same[: PER_MODE - 1], shortest]}
    return list(picked.values())


def _as_ride(flight: FlightOffer, query: RideQuery, km: int | None) -> RideOffer:
    first, last = flight.outbound[0], flight.outbound[-1]
    in_air = flight.outbound_minutes or int((last.arrival - first.departure).total_seconds() // 60)
    return RideOffer(
        provider=flight.provider,
        seller=", ".join(dict.fromkeys(s.carrier for s in flight.outbound)),
        total_price=flight.total_price,
        currency=flight.currency,
        url=flight.url,
        checked_at=flight.checked_at,
        mode="plane",
        start=query.start,
        end=query.end,
        day=query.day,
        people=query.people,
        minutes=in_air + AIRPORT_TIME,
        km=km,
        departure=first.departure,
        arrival=last.arrival,
        from_place=first.from_airport,
        to_place=last.to_airport,
        changes=len(flight.outbound) - 1,
    )


def _guessed_road(query: RideQuery, start: Place, end: Place) -> list[RideOffer]:
    """Nobody said if there is a road, so it is only for when nothing better is known."""
    if not (km := distance(start, end)):
        return []
    way = Way(mode="car", minutes=round(km * ROAD / ROAD_KMH * 6) * 10)
    return [_without_price(way, query, start, end).model_copy(update={"provider": "estimate"})]


def _without_price(way: Way, query: RideQuery, start: Place, end: Place) -> RideOffer:
    return RideOffer(
        provider=ROADS if way.mode == "car" else "google_maps",
        seller=", ".join(way.carriers[:3]),
        total_price=0,
        price_known=False,
        currency="PLN",
        url=way.url or page(start, end, car=way.mode == "car"),
        mode=way.mode,
        start=query.start,
        end=query.end,
        day=query.day,
        people=query.people,
        minutes=way.minutes,
        km=distance(start, end),
        changes=way.changes,
    )
