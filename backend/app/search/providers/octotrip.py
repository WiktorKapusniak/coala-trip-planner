"""Prices of hired cars from https://octotrip.app, without a key.

It compares the offers of DiscoverCars for exact hours. The links lead there through OctoTrip, which
earns a commission, and the price stays the same.
"""

import asyncio
import json
import re
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from app.search.airports import name_of
from app.search.cache import TimedCache
from app.search.providers.base import ProviderError, ToolCaller
from app.search.schemas import CarClass, HireOffer, HireQuery

NAME = "octotrip"
KEEP_SECONDS = 3600
WAIT_SECONDS = 25
# The server allows one question a second and gets slow when more come together.
AT_ONCE = 3
# Drivers of this age pay no extra fee, and nobody said how old they are.
AGE = 30
# A day with less than this in the price is not enough for a tour.
KM_A_DAY = 100
# Four people with bags do not fit in the smallest cars.
SMALL = "MNEH"
OTHERS = 4
MILE = 1.609


class OctoTrip:
    name = NAME

    def __init__(self, call: ToolCaller) -> None:
        self._call = call
        self._cache = TimedCache(KEEP_SECONDS)
        self._turns = asyncio.Semaphore(AT_ONCE)

    async def search(self, query: HireQuery) -> HireOffer | None:
        """The cheapest car that suits them, or None when there is none."""
        question = {
            # The code alone means something else here: CTA is a street in Chicago.
            "location": _airport(query.pickup),
            "pickup_date": query.start.date().isoformat(),
            "pickup_time": f"{query.start:%H:%M}",
            "dropoff_date": query.end.date().isoformat(),
            "dropoff_time": f"{query.end:%H:%M}",
            "currency": "PLN",
            "language": "pl",
            "age": AGE,
        }
        if query.dropoff != query.pickup:
            question["dropoff_location"] = _airport(query.dropoff)
        key = tuple(question.values())
        if (saved := self._cache.get(key)) is None:
            async with self._turns:
                try:
                    async with asyncio.timeout(WAIT_SECONDS):
                        answer = await self._call("search", question)
                except TimeoutError as error:
                    raise ProviderError("OctoTrip nie odpowiada") from error
            self._cache.put(key, _read(answer))
            saved = self._cache.get(key)
        return pick(saved[1], query)


def _airport(code: str) -> str:
    if name := name_of(code):
        return name
    raise ProviderError(f"Nieznane lotnisko {code}")


def _read(answer: dict[str, Any]) -> dict[str, Any]:
    try:
        found = json.loads(answer["result"]) if "result" in answer else answer
    except (TypeError, ValueError) as error:
        raise ProviderError("OctoTrip zwraca nieczytelną odpowiedź") from error
    if found.get("error") not in (None, "no_results", "location_not_found"):
        raise ProviderError(f"OctoTrip: {str(found['error'])[:80]}")
    return found


def pick(found: dict[str, Any], query: HireQuery) -> HireOffer | None:
    cars = [
        car for car in found.get("results") or [] if car.get("price") and car.get("booking_url")
    ]
    places = [found.get(f"{end}_location_resolved") or "" for end in ("pickup", "dropoff")]
    # A wrong town would give a price of a car that they never get to.
    if not cars or not all("airport" in place.lower() for place in places):
        return None
    days = found["rental_days"]
    enough = max(KM_A_DAY * days, query.km or 0)
    cars = [
        car
        for car in cars
        if car.get("currency") == "PLN"
        and (car.get("passengers") or 0) >= query.people
        and (not query.automatic or car.get("transmission") == "automatic")
    ]
    cars = _if_any(cars, lambda car: query.people < 4 or (car.get("sipp") or "")[:1] not in SMALL)
    # Nobody knows what charging costs on the way.
    cars = _if_any(cars, lambda car: not _is_electric(car))
    cars = _if_any(cars, lambda car: _has_enough(car, enough))
    if not cars:
        return None
    cars.sort(key=lambda car: car["price"])
    best = cars[0]
    # The cheapest of every other class, for a bigger one or an automatic.
    classes = {car["category"]: _class(car) for car in reversed(cars)}
    classes.pop(best["category"])
    others = sorted(classes.values(), key=lambda one: one.total_price)
    return HireOffer(
        provider=NAME,
        seller=best["vendor"],
        total_price=_money(best["price"]),
        currency="PLN",
        url=best["booking_url"],
        name=" ".join(best["name"].split()),
        category=best["category"],
        automatic=best.get("transmission") == "automatic",
        electric=_is_electric(best),
        seats=best["passengers"],
        pickup=query.pickup,
        dropoff=query.dropoff,
        pickup_place=places[0],
        dropoff_place=places[1],
        start=query.start,
        end=query.end,
        days=days,
        km_limit=_km(best),
        km_known=_is_unlimited(best) or _km(best) is not None,
        deposit=_money(best["deposit"]) if best.get("deposit") else None,
        excess=_money(best["excess"]) if best.get("excess") else None,
        free_cancellation=bool(best.get("free_cancellation")),
        others=others[:OTHERS],
    )


def _if_any(
    cars: list[dict[str, Any]], suits: Callable[[dict[str, Any]], bool]
) -> list[dict[str, Any]]:
    """Only those that suit, unless that leaves nothing."""
    return [car for car in cars if suits(car)] or cars


def _is_electric(car: dict[str, Any]) -> bool:
    """The last letter of the code that all hire companies use."""
    return (car.get("sipp") or "").upper()[3:4] in ("E", "C")


def _is_unlimited(car: dict[str, Any]) -> bool:
    return (car.get("mileage") or "").lower() == "unlimited"


def _km(car: dict[str, Any]) -> int | None:
    """ "1050 Mi" for the whole time, or None without a limit and when the source is not sure."""
    found = re.fullmatch(r"(\d+) (km|mi)", (car.get("mileage") or "").lower())
    if not found or not int(found[1]):
        return None
    return round(int(found[1]) * (MILE if found[2] == "mi" else 1))


def _has_enough(car: dict[str, Any], km: int) -> bool:
    return _is_unlimited(car) or (_km(car) or 0) >= km


def _class(car: dict[str, Any]) -> CarClass:
    return CarClass(
        name=" ".join(car["name"].split()),
        category=car["category"],
        automatic=car.get("transmission") == "automatic",
        seats=car["passengers"],
        total_price=_money(car["price"]),
        url=car["booking_url"],
    )


def _money(amount: float) -> Decimal:
    return Decimal(str(amount)).quantize(Decimal("0.01"))
