import asyncio
import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import httpx

from app.search.cache import TimedCache
from app.search.google_link import google_link
from app.search.providers.base import ProviderError
from app.search.schemas import FlightOffer, FlightQuery, Segment
from app.search.tickets import pair_ways

NAME = "google_flights"
SELLER = "Google Flights"
URL = "https://serpapi.com/search.json"
KEEP_SECONDS = 3 * 3600
# Airlines whose return fare is simply two one-way fares.
LOW_COST = {
    *("FR", "RK", "W6", "W4", "W9", "5W", "U2", "EC", "DS", "VY", "V7"),
    *("HV", "TO", "DY", "D8", "LS", "PC", "EW"),
}


class SerpApiFlights:
    """Google Flights, asked in every search, also when the other sources are silent.

    The free plan has 250 requests a month, so we ask only about chosen dates and remember the
    answers. A return trip takes two requests in both ways of asking:
    - each way separately, which gives every pair of flights, right for low-cost airlines,
    - as one return ticket, right for airlines that price it lower than two one-way tickets. Then
      the way back is known only for the cheapest way there.
    """

    name = NAME

    def __init__(self, client: httpx.AsyncClient, api_key: str) -> None:
        self._client = client
        self._api_key = api_key
        self._cache = TimedCache(KEEP_SECONDS)

    async def search(
        self,
        query: FlightQuery,
        origins: set[str],
        destinations: set[str],
        departure: date,
        back: date | None,
        separate: bool = False,
    ) -> list[FlightOffer]:
        there = self._params(query, origins, destinations, departure)
        if back is None:
            return await self._one_way(there, query)
        if separate:
            outbound, inbound = await asyncio.gather(
                self._one_way(there, query),
                self._one_way(self._params(query, destinations, origins, back), query),
            )
            return pair_ways(outbound, inbound)
        there |= {"type": 1, "return_date": back.isoformat()}
        items = _items((await self._get(there))[1])
        if not items:
            return []
        cheapest = min(items, key=lambda i: i["price"])
        params = there | {"departure_token": cheapest["departure_token"]}
        checked_at, returns = await self._get(params)
        return [
            _offer(cheapest, i, i["price"], returns, query, checked_at) for i in _items(returns)
        ]

    @staticmethod
    def _params(
        query: FlightQuery, origins: set[str], destinations: set[str], day: date
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "engine": "google_flights",
            "departure_id": ",".join(sorted(origins)),
            "arrival_id": ",".join(sorted(destinations)),
            "outbound_date": day.isoformat(),
            "type": 2,
            "currency": query.currency,
            "adults": query.adults,
            "children": query.children,
            "bags": query.cabin_bags,
            "sort_by": 2,
            "gl": "pl",
        }
        if query.max_stops is not None and query.max_stops <= 2:
            params["stops"] = query.max_stops + 1
        return params

    async def _one_way(self, params: dict[str, Any], query: FlightQuery) -> list[FlightOffer]:
        checked_at, data = await self._get(params)
        offers = [_offer(i, None, i["price"], data, query, checked_at) for i in _items(data)]
        return sorted(offers, key=lambda o: o.total_price)

    async def _get(self, params: dict[str, Any]) -> tuple[datetime, dict[str, Any]]:
        key = json.dumps(params, sort_keys=True)
        if saved := self._cache.get(key):
            return saved
        # The key travels in the address, so errors must never quote the request.
        try:
            response = await self._client.get(URL, params=params | {"api_key": self._api_key})
        except httpx.HTTPError:
            raise ProviderError("SerpApi nie odpowiada") from None
        if response.status_code == 429:
            raise ProviderError("Skończył się miesięczny limit SerpApi, brak cen z Google Flights")
        if response.status_code != 200:
            raise ProviderError(f"SerpApi zwraca błąd {response.status_code}")
        data = response.json()
        return self._cache.put(key, data), data


def only_low_cost(flight: FlightOffer) -> bool:
    segments = [*flight.outbound, *flight.inbound]
    return all(s.flight_number[:2] in LOW_COST for s in segments)


def _items(data: dict[str, Any]) -> list[dict[str, Any]]:
    items = [*(data.get("best_flights") or []), *(data.get("other_flights") or [])]
    return [i for i in items if i.get("price")]


def _offer(
    outbound: dict[str, Any],
    inbound: dict[str, Any] | None,
    price: int,
    data: dict[str, Any],
    query: FlightQuery,
    checked_at: datetime,
) -> FlightOffer:
    offer = FlightOffer(
        provider=NAME,
        seller=SELLER,
        total_price=Decimal(price),
        currency=query.currency,
        url="",
        checked_at=checked_at,
        outbound=[_segment(s) for s in outbound["flights"]],
        inbound=[_segment(s) for s in inbound["flights"]] if inbound else [],
        outbound_minutes=outbound.get("total_duration"),
        inbound_minutes=inbound.get("total_duration") if inbound else None,
        cabin_bags=query.cabin_bags,
    )
    # SerpApi links only to the general search.
    offer.url = google_link(offer, query.adults, query.children, query.currency)
    return offer


def _segment(item: dict[str, Any]) -> Segment:
    start, end = item["departure_airport"], item["arrival_airport"]
    return Segment(
        carrier=item["airline"],
        flight_number=item["flight_number"].replace(" ", ""),
        from_airport=start["id"],
        to_airport=end["id"],
        departure=datetime.strptime(start["time"], "%Y-%m-%d %H:%M"),
        arrival=datetime.strptime(end["time"], "%Y-%m-%d %H:%M"),
    )
