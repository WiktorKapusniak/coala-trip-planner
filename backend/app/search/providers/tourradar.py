"""Tours of a few days from TourRadar: safaris, treks, deserts. It has none for a single day.

Only the tools that read are used. The others book, or send messages to the organisers.
"""

import asyncio
import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from app.search.providers.base import ProviderError, ToolCaller
from app.search.providers.nbp import Rates
from app.search.schemas import Departure, TourDay, TourOffer, TourQuery

NAME = "tourradar"
CURRENCY = "EUR"  # The server does not know PLN.
PRICE = re.compile(rf"{CURRENCY}\s*([\d,]+(?:\.\d+)?)")
RATING = re.compile(r"([\d.]+)/5(?: \((\d+) review)?")
AGES = re.compile(r"(\d+)")


class TourRadarTours:
    name = NAME

    def __init__(self, call: ToolCaller, rates: Rates) -> None:
        self._call, self._rates = call, rates

    async def search(self, query: TourQuery, city: str) -> list[TourOffer]:
        """Tours that start and end in the city, because the flight home leaves from there."""
        arguments = {
            "query": query.wish,
            "start_city": city,
            "end_city": city,
            "departure": _departure(query),
            "duration_days": {"min": query.min_days, "max": query.max_days},
            "currency": CURRENCY,
        }
        data, rate = await asyncio.gather(
            self._call("search_tours", arguments), self._rates.in_pln(CURRENCY)
        )
        items = data.get("tours")
        if not isinstance(items, list):
            raise ProviderError("TourRadar: nieoczekiwana odpowiedź")
        # A city it does not know is ignored, and tours from the whole world come back.
        if any(unknown.get("input") == city for unknown in data.get("not_understood") or []):
            return []
        return [offer for item in items if (offer := parse(item, query, city, rate))]

    async def details(self, offer: TourOffer, query: TourQuery) -> TourOffer:
        """Adds the days of the tour, what the price covers and the price on every date."""
        tour = {"tour_id": int(offer.code), "currency": CURRENCY}
        # The usual price is for a bed in a double room, so one person has to pay more.
        room = "single" if query.people == 1 else "shared"
        more, dates, rate = await asyncio.gather(
            self._call("get_tour", tour),
            self._call("get_tour_dates", tour | {"departure": _departure(query), "room": room}),
            self._rates.in_pln(CURRENCY),
        )
        departures = [
            Departure(day=date.fromisoformat(row["date"]), price_per_person=_pln(price, rate))
            for row in dates.get("departures") or []
            if (price := _amount(row.get("price")))
        ]
        if not departures:
            raise ProviderError(f"TourRadar: brak terminów wycieczki {offer.name}")
        cheapest = min(d.price_per_person for d in departures)
        ages = AGES.search(more.get("ages") or "")
        return offer.model_copy(
            update={
                "price_per_person": cheapest,
                "total_price": cheapest * offer.people,
                "original_price": min(_amount(d["price"]) for d in dates["departures"]),
                "departures": departures,
                "itinerary": _itinerary(more.get("itinerary") or [], offer.days),
                "included": _texts(more.get("included")),
                "excluded": _texts(more.get("not_included")),
                "meeting_point": more.get("start_point"),
                "min_age": int(ages[1]) if ages else None,
                "reviews": more.get("reviews_count") or offer.reviews,
            }
        )


def parse(item: dict[str, Any], query: TourQuery, city: str, rate: Decimal) -> TourOffer | None:
    price = _amount(item.get("price_from"))
    days = item.get("days")
    if not (price and item.get("url") and days and query.min_days <= days <= query.max_days):
        return None
    each = _pln(price, rate)
    rating = RATING.search(item.get("rating") or "")
    return TourOffer(
        provider=NAME,
        seller="TourRadar",
        total_price=each * query.people,
        currency="PLN",
        url=item["url"],
        code=str(item["tour_id"]),
        name=item["name"],
        people=query.people,
        price_per_person=each,
        original_price=price,
        original_currency=CURRENCY,
        days=days,
        starts_in=city,
        rating=float(rating[1]) if rating else None,
        reviews=int(rating[2]) if rating and rating[2] else None,
    )


def _departure(query: TourQuery) -> dict[str, str]:
    """They sleep a night in the city before the tour and another one after it."""
    last = query.end - timedelta(days=query.min_days)
    first = query.start + timedelta(days=1)
    return {"from": first.isoformat(), "to": max(first, last).isoformat()}


def _amount(text: str | None) -> Decimal | None:
    """ "EUR 1,504 (was 1,583, -5%), departing 2027-02-10" -> 1504"""
    found = PRICE.search(text or "")
    return Decimal(found[1].replace(",", "")) if found else None


def _pln(price: Decimal, rate: Decimal) -> Decimal:
    return (price * rate).quantize(Decimal("0.01"))


def _itinerary(rows: list[dict[str, Any]], days: int) -> list[TourDay]:
    """Empty unless there is one row for each day, because the plan needs exactly that."""
    if len(rows) != days:
        return []
    return [
        TourDay(
            title=row.get("title") or f"Day {number}",
            summary=row.get("summary"),
            meals=row.get("meals"),
        )
        for number, row in enumerate(rows, 1)
    ]


def _texts(groups: dict[str, list[str]] | None) -> list[str]:
    return [text for texts in (groups or {}).values() for text in texts]
