from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.search.places import Place
from app.search.providers.base import ProviderError, ToolCaller
from app.search.schemas import FlightOffer, FlightQuery, Segment, shifted

NAME = "kiwi"
CENT = Decimal("0.01")
# Kiwi and the place lookup name a few countries differently.
COUNTRY_ALIASES = {
    "czech republic": "czechia",
    "turkey": "türkiye",
    "the netherlands": "netherlands",
}


class KiwiFlights:
    name = NAME

    def __init__(self, call: ToolCaller) -> None:
        self._call = call

    async def search(
        self, query: FlightQuery, origin: Place, destination: Place
    ) -> tuple[list[FlightOffer], list[str]]:
        data = await self._call("search-flight", build_arguments(query, origin, destination))
        if data.get("error"):
            raise ProviderError(f"Kiwi: {data['error']}")
        items = data.get("itineraries") or []
        right = [i for i in items if goes_between(i, origin, destination)]
        warnings = []
        if len(right) < len(items):
            warnings.append(
                f"Kiwi pomyliło miasta na trasie {origin.name}–{destination.name}; "
                f"odrzucone oferty: {len(items) - len(right)}"
            )
        return [parse(item, query) for item in right if comes_back(item)], warnings


def build_arguments(query: FlightQuery, origin: Place, destination: Place) -> dict[str, Any]:
    arguments: dict[str, Any] = {
        "flyFrom": origin.name,
        "flyTo": destination.name,
        "departureDate": f"{shifted(query.departure_date, -query.flex_days):%d/%m/%Y}",
        "departureDateTo": f"{shifted(query.departure_date, query.flex_days):%d/%m/%Y}",
        "adults": query.adults,
        "children": query.children,
        "currency": query.currency,
        "locale": "en",
        "sort": "price",
    }
    if query.return_date and query.nights:
        spread = query.flex_days + query.nights_tolerance
        first_return = max(shifted(query.return_date, -spread), shifted(query.departure_date, 0))
        arguments |= {
            "returnDate": f"{first_return:%d/%m/%Y}",
            "returnDateTo": f"{shifted(query.return_date, spread):%d/%m/%Y}",
        }
        if spread:
            # Counted from landing, so an overnight flight on the exact dates would not fit.
            arguments |= {
                "nights_in_dst_from": max(1, query.nights - query.nights_tolerance),
                "nights_in_dst_to": query.nights + query.nights_tolerance,
            }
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
    first, last = segments[0], segments[-1]
    return _is_place(first["fromCity"], first["fromCountry"], origin) and _is_place(
        last["toCity"], last["toCountry"], destination
    )


def comes_back(item: dict[str, Any]) -> bool:
    """Kiwi may fly to Oslo and return from Vilnius, which is useless with one hotel."""
    if not item.get("inbound"):
        return True
    there, back = item["outbound"]["segments"], item["inbound"]["segments"]
    return (there[0]["fromCity"], there[-1]["toCity"]) == (back[-1]["toCity"], back[0]["fromCity"])


def _is_place(city: str | None, country: str | None, place: Place) -> bool:
    if place.country is None:
        return True
    return _country(country) == _country(place.country) or city == place.name


def _country(name: str | None) -> str:
    key = (name or "").casefold()
    return COUNTRY_ALIASES.get(key, key)


def parse(item: dict[str, Any], query: FlightQuery) -> FlightOffer:
    bags = item.get("baggage") or {}
    return FlightOffer(
        provider=NAME,
        seller="Kiwi.com",
        total_price=Decimal(str(item["price"])).quantize(CENT, ROUND_HALF_UP),
        currency=query.currency,
        url=item["bookingUrl"],
        outbound=_segments(item["outbound"]),
        inbound=_segments(item["inbound"]) if item.get("inbound") else [],
        outbound_minutes=_minutes(item["outbound"]),
        inbound_minutes=_minutes(item.get("inbound")),
        cabin_bags=bags.get("cabinBag", 0),
        checked_bags=bags.get("checkedBag", 0),
    )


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
