import asyncio
import logging
import re
from decimal import Decimal
from typing import Any
from urllib.parse import unquote, urlsplit

from app.search.places import Place
from app.search.providers.base import PlaceError, ProviderError, ToolCaller
from app.search.schemas import PriceSource, StayOffer, StayQuery, StayType

NAME = "trivago"
MAX_ROUNDS = 6
# For a person and a night. Most cheap stays cost less, in złoty, euro or pounds.
LOW_PRICE = 150
# Capsule hotels and dormitories that a mixed group cannot book.
SINGLE_SEX = re.compile(r"\b(fe)?male only\b|\b(wo)?men only\b", re.IGNORECASE)
# A cabin on a ship that sails away in the night, sold among the hotels of the port.
SAILS_AWAY = re.compile(r"\b(ferry|cruise(line)?)\b.*\bto\b", re.IGNORECASE)
# Popular hotels fill the answer. With this filter it is full of flats, also those from Airbnb.
FLATS = {"filters": {"kitchen": True}}
# The kind of a stay is only in its link: ".../lm/hostel-schronisko-tamni-bangkok?cip=...".
TYPES: dict[str, StayType] = {
    "cały-dom-apartament": "apartment",
    "aparthotel": "aparthotel",
    "hostel": "hostel",
    "hostal": "guesthouse",
    "pensjonat": "guesthouse",
    "ośrodek-wypoczynkowy": "resort",
    "hotel": "hotel",
}

ROOM = re.compile(
    r"habitaci|\brooms?\b|\bstanz[ae]\b|\bcamer[ae]\b|\bzimmer\b|\bpok[oó]j", re.IGNORECASE
)
HOTEL = re.compile(r"\bhotel\b", re.IGNORECASE)
FLAT = re.compile(r"apar|apt|flat|studio|appart", re.IGNORECASE)

log = logging.getLogger(__name__)


class TrivagoStays:
    name = NAME

    def __init__(self, call: ToolCaller) -> None:
        self._call = call

    async def search(self, query: StayQuery, place: Place) -> tuple[list[StayOffer], bool]:
        """Returns offers and whether Trivago has nothing cheaper.

        One request returns about 25 popular hotels, not the cheapest ones. So we ask again
        "anything below the best price so far?" until the answer is no.

        For a city and dates nobody has asked about lately, Trivago collects prices for about
        eight seconds. Questions asked during that time wait together, and the later ones take
        one or two. That is why a guess at a low price and the same questions about flats go out
        together with the first question. They only add to it, so they may fail.
        """
        if place.latitude is None or place.longitude is None:
            raise PlaceError("Do szukania noclegów potrzebna jest nazwa miasta, a nie kod lotniska")
        offers: dict[str, StayOffer] = {}
        limit = query.max_total
        people = query.adults + len(query.children_ages)
        low = LOW_PRICE * people * query.nights
        extras = [self._ask_more(query, place, limit, FLATS)]
        if not limit:
            extras += [self._ask_more(query, place, low), self._ask_more(query, place, low, FLATS)]
        for _ in range(MAX_ROUNDS):
            answers = await asyncio.gather(self._ask(query, place, limit), *extras)
            extras = []
            found = [pair for answer in answers for pair in answer.items()]
            for key, offer in found:
                if key not in offers or offer.total_price < offers[key].total_price:
                    offers[key] = offer
            if not found:
                return list(offers.values()), True
            cheapest = min(o.total_price for o in offers.values())
            next_limit = int(cheapest) - 1
            if next_limit < 1 or (limit is not None and next_limit >= limit):
                break
            limit = next_limit
        return list(offers.values()), False

    async def _ask_more(self, *question: Any) -> dict[str, StayOffer]:
        try:
            return await self._ask(*question)
        except ProviderError as error:
            log.warning("An additional question about stays failed: %s", error)
            return {}

    async def _ask(
        self, query: StayQuery, place: Place, limit: int | None, more: dict[str, Any] | None = None
    ) -> dict[str, StayOffer]:
        """One request: up to 25 stays below the limit, by their number at Trivago."""
        data = await self._call(
            "trivago-accommodation-radius-search",
            build_arguments(query, place, limit) | (more or {}),
        )
        items = data.get("accommodations")
        if items is None:
            if "No accommodations" in str(data.get("error")):
                return {}
            raise ProviderError(f"Trivago: {data.get('error', 'nieoczekiwana odpowiedź')}")
        return {i["accommodation_id"]: o for i in items if (o := parse(i, query))}


def build_arguments(query: StayQuery, place: Place, limit: int | None) -> dict[str, Any]:
    arguments: dict[str, Any] = {
        "latitude": place.latitude,
        "longitude": place.longitude,
        "arrival": query.check_in.isoformat(),
        "departure": query.check_out.isoformat(),
        "adults": query.adults,
        "rooms": query.rooms,
        "country": "PL",
        "language": "PL_PL",
        "currency": query.currency,
    }
    if query.children_ages:
        arguments["children"] = len(query.children_ages)
        arguments["children_ages"] = "-".join(map(str, query.children_ages))
    if query.min_rating:
        arguments["review_rating"] = {f"rating{query.min_rating.replace('.', '')}": True}
    if query.min_stars:
        stars = range(query.min_stars, 6)
        arguments["hotel_rating"] = {f"{n}star": True for n in stars}
    if limit is not None:
        arguments["price_range"] = {"budgetType": "PRICE_PER_STAY", "maxPrice": limit}
    return arguments


def parse(item: dict[str, Any], query: StayQuery) -> StayOffer | None:
    deals = [d for d in item.get("deals") or [] if d.get("currency") == query.currency]
    name = item["accommodation_name"]
    if not deals or SINGLE_SEX.search(name) or SAILS_AWAY.search(name):
        return None
    # Trivago lists a promoted deal first, so the order says nothing about the price.
    deals.sort(key=lambda d: parse_price(d["price_per_stay"]))
    best, *others = deals
    rating, reviews = item.get("review_rating"), item.get("review_count")
    return StayOffer(
        provider=NAME,
        seller=best["advertiser"],
        total_price=parse_price(best["price_per_stay"]),
        currency=query.currency,
        url=best["deal_url"],
        other_prices=[
            PriceSource(
                provider=NAME,
                seller=d["advertiser"],
                total_price=parse_price(d["price_per_stay"]),
                url=d["deal_url"],
            )
            for d in others
        ],
        name=name,
        stay_type=read_type(best["deal_url"], name),
        check_in=query.check_in,
        check_out=query.check_out,
        stars=item.get("hotel_rating") or None,
        rating=float(rating.replace(",", ".")) if rating else None,
        reviews=int(re.sub(r"\D", "", reviews)) if reviews else None,
        latitude=item.get("latitude"),
        longitude=item.get("longitude"),
        location_hint=item.get("distance"),
        image_url=item.get("main_image"),
        amenities=[a.strip() for a in (item.get("top_amenities") or "").split(",") if a.strip()],
        conditions=[a["name"] for a in best.get("price_attributes") or []],
    )


def read_type(url: str, name: str = "") -> StayType | None:
    """The link of a hotel often starts with its name instead of the kind, and single rooms are
    called flats as well: "Habitaciones Gran Via"."""
    slug = unquote(urlsplit(url).path).rsplit("/", 1)[-1]
    kind = next((kind for start, kind in TYPES.items() if slug.startswith(f"{start}-")), None)
    if kind == "apartment" and ROOM.search(name) and not FLAT.search(name):
        return None
    if kind is None and HOTEL.search(name):
        return "hotel"
    return kind


def parse_price(text: str) -> Decimal:
    """Reads "6 282 zł", "€1,234" and "1.234,50 €"."""
    number = re.sub(r"[^\d.,]", "", text)
    match = re.fullmatch(r"([\d.,]*?)(?:[.,](\d{1,2}))?", number)
    if not match or not match[1]:
        raise ProviderError(f"Trivago: nieczytelna cena {text!r}")
    return Decimal(f"{re.sub(r'[.,]', '', match[1])}.{match[2] or '0'}")
