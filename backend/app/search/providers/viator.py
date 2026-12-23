"""Tours, tickets and activities from Viator, one of the biggest sellers in the world."""

import math
import re
import uuid
from decimal import Decimal
from typing import Any
from urllib.parse import unquote, urlsplit

from app.search.providers.base import ProviderError, ToolCaller
from app.search.schemas import TourOffer, TourQuery

NAME = "viator"
DAY = 24 * 60
IMAGE_SIZE = {"{w}": "720", "{h}": "480"}
# Rides from the airport come up in every search, and they are no tours.
RIDE = re.compile(r"\b(transfers?|pick-?up|shuttle|taxi)\b", re.IGNORECASE)
TOUR = re.compile(
    r"\b(tours?|trips?|safaris?|cruises?|excursions?|tickets?|visits?|class)\b", re.IGNORECASE
)


class ViatorTours:
    name = NAME

    def __init__(self, call: ToolCaller) -> None:
        self._call = call

    async def search(self, query: TourQuery, city: str) -> list[TourOffer]:
        """At most ten tours, in the order of Viator. The dates are the days of the trip."""
        arguments = {
            "searchTerm": query.wish if city.lower() in query.wish.lower() else _term(query, city),
            "startDate": query.start.isoformat(),
            "endDate": query.end.isoformat(),
            "currency": "PLN",
            "limit": 10,
            # The server wants one for each talk. It means nothing to us, so it is random.
            "sessionId": str(uuid.uuid4()),
        }
        data = await self._call("search_experiences", arguments)
        items = data.get("experiences")
        if not isinstance(items, list):
            raise ProviderError("Viator: nieoczekiwana odpowiedź")
        return [offer for item in items if (offer := parse(item, query))]

    async def details(self, offer: TourOffer) -> TourOffer:
        """Adds what the search leaves out: what the price covers and where the tour starts."""
        arguments = {"code": offer.code, "currency": "PLN", "sessionId": str(uuid.uuid4())}
        data = await self._call("get_experience_details", arguments)
        more = data.get("experienceDetails")
        if not isinstance(more, dict):
            raise ProviderError("Viator: nieoczekiwana odpowiedź")
        logistics = more.get("logistics") or {}
        start = next(iter(logistics.get("start") or []), {})
        pickup = (logistics.get("travelerPickup") or {}).get("pickupOptionType") or ""
        ages = [band["startAge"] for band in more.get("ageBands") or [] if "startAge" in band]
        return offer.model_copy(
            update={
                "included": _texts(more.get("inclusions")),
                "excluded": _texts(more.get("exclusions")),
                "private": bool(more.get("privateTour")),
                "meeting_point": start.get("address") or start.get("name"),
                "pickup": pickup.startswith("PICKUP"),
                "min_age": min(ages, default=None),
            }
        )


def _term(query: TourQuery, city: str) -> str:
    return f"{query.wish} from {city}" if query.max_days > 1 else f"{query.wish} {city}"


def parse(item: dict[str, Any], query: TourQuery) -> TourOffer | None:
    """None when it is no tour, has no price or takes more or fewer days than wanted."""
    name, price, url = item.get("title"), item.get("fromPrice"), item.get("clickOffToLander")
    if not (name and price and url and item.get("code")):
        return None
    category = (item.get("keyAttributes") or {}).get("mainCategory") or ""
    if RIDE.search(category) or (RIDE.search(name) and not TOUR.search(name)):
        return None
    minutes = _minutes(item.get("duration") or {})
    days = max(1, math.ceil((minutes or 0) / DAY))
    if not query.min_days <= days <= query.max_days:
        return None
    each = Decimal(str(price))
    features = (item.get("keyAttributes") or {}).get("features") or []
    return TourOffer(
        provider=NAME,
        seller="Viator",
        total_price=each * query.people,
        currency="PLN",
        url=url,
        code=item["code"],
        name=name,
        people=query.people,
        price_per_person=each,
        minutes=minutes,
        days=days,
        starts_in=_city(url),
        private="PRIVATE_TOUR" in features,
        rating=round(item["rating"], 1) if item.get("rating") else None,
        reviews=item.get("reviewCount"),
        free_cancellation=bool(item.get("freeCancellation")),
        image_url=_image(item.get("thumbnail")),
    )


def _minutes(duration: dict[str, Any]) -> int | None:
    return duration.get("fixedDurationInMinutes") or duration.get("variableDurationToMinutes")


def _city(url: str) -> str | None:
    """https://www.viator.com/tours/Rome/... Usually the start, sometimes the place they visit."""
    parts = urlsplit(url).path.split("/")
    return unquote(parts[2]).replace("-", " ") if len(parts) > 3 and parts[1] == "tours" else None


def _image(url: str | None) -> str | None:
    for placeholder, size in IMAGE_SIZE.items():
        url = url and url.replace(placeholder, size)
    return url


def _texts(items: list[dict[str, Any]] | None) -> list[str]:
    return [text for i in items or [] if (text := (i.get("typeDescription") or "").strip())]
