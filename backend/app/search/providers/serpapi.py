from datetime import date, datetime
from decimal import Decimal
from typing import Any

import httpx

from app.search.providers.base import ProviderError
from app.search.schemas import FlightOffer, FlightQuery, Segment

NAME = "google_flights"
URL = "https://serpapi.com/search.json"


class SerpApiFlights:
    """Google Flights as a second opinion on the price.

    The free plan has 250 requests a month, so we ask only about chosen dates. A return trip
    takes two requests: one for the way there and one for the way back.
    """

    name = NAME

    def __init__(self, client: httpx.AsyncClient, api_key: str) -> None:
        self._client = client
        self._api_key = api_key

    async def search(
        self,
        query: FlightQuery,
        origins: set[str],
        destinations: set[str],
        departure: date,
        back: date | None,
    ) -> list[FlightOffer]:
        params: dict[str, Any] = {
            "engine": "google_flights",
            "departure_id": ",".join(sorted(origins)),
            "arrival_id": ",".join(sorted(destinations)),
            "outbound_date": departure.isoformat(),
            "type": 1 if back else 2,
            "currency": query.currency,
            "adults": query.adults,
            "children": query.children,
            "bags": query.cabin_bags,
            "sort_by": 2,
            "gl": "pl",
        }
        if back:
            params["return_date"] = back.isoformat()
        if query.max_stops is not None and query.max_stops <= 2:
            params["stops"] = query.max_stops + 1
        there = await self._get(params)
        items = _items(there)
        if not back:
            return [_offer(i, None, i["price"], there, query) for i in items]
        if not items:
            return []
        cheapest = min(items, key=lambda i: i["price"])
        returns = await self._get(params | {"departure_token": cheapest["departure_token"]})
        return [_offer(cheapest, i, i["price"], returns, query) for i in _items(returns)]

    async def _get(self, params: dict[str, Any]) -> dict[str, Any]:
        # The key travels in the address, so errors must never quote the request.
        try:
            response = await self._client.get(URL, params=params | {"api_key": self._api_key})
        except httpx.HTTPError:
            raise ProviderError("SerpApi is not responding") from None
        if response.status_code != 200:
            raise ProviderError(f"SerpApi answered with status {response.status_code}")
        return response.json()


def _items(data: dict[str, Any]) -> list[dict[str, Any]]:
    items = [*(data.get("best_flights") or []), *(data.get("other_flights") or [])]
    return [i for i in items if i.get("price")]


def _offer(
    outbound: dict[str, Any],
    inbound: dict[str, Any] | None,
    price: int,
    data: dict[str, Any],
    query: FlightQuery,
) -> FlightOffer:
    return FlightOffer(
        provider=NAME,
        seller="Google Flights",
        total_price=Decimal(price),
        currency=query.currency,
        url=data["search_metadata"]["google_flights_url"],
        outbound=[_segment(s) for s in outbound["flights"]],
        inbound=[_segment(s) for s in inbound["flights"]] if inbound else [],
        outbound_minutes=outbound.get("total_duration"),
        inbound_minutes=inbound.get("total_duration") if inbound else None,
        cabin_bags=query.cabin_bags,
    )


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
