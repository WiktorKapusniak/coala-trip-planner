"""Prices of hired cars from https://carrentalbrain.com, without a key.

It compares the offers of DiscoverCars for exact hours. Its terms let an assistant ask for the trip
of one person, and want its name and a link next to the price. The links lead to DiscoverCars and
earn it a commission, and the price stays the same.
"""

import asyncio
import re
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from typing import Any

from app.search.cache import TimedCache
from app.search.providers.base import ProviderError, ToolCaller
from app.search.schemas import CarClass, HireOffer, HireQuery

NAME = "car_rental_brain"
KEEP_SECONDS = 3600
WAIT_SECONDS = 25
AT_ONCE = 3
MOST = 20
# Nobody said how old the driver is. At this age there is no extra fee.
AGE = 30
# Prices can differ by the country of the driver, and this app speaks Polish.
RESIDENCE = "PL"
# Below this most people complain about the desk: hidden fees, long queues.
GOOD = 7
# Four people with bags do not fit in the smallest cars.
FAMILY = 4
OTHERS = 4
WHERE = {
    "In terminal": "w terminalu",
    "Outside of terminal": "przy terminalu",
    "Car rental center": "centrum wypożyczalni",
    "Free shuttle service": "dojazd darmowym busem",
    "Meet & Greet": "ktoś czeka na lotnisku",
}


class CarRentalBrain:
    def __init__(self, call: ToolCaller) -> None:
        self._call = call
        self._cache = TimedCache(KEEP_SECONDS)
        self._turns = asyncio.Semaphore(AT_ONCE)

    async def search(self, query: HireQuery) -> HireOffer | None:
        """The cheapest car that suits them, or None when there is none."""
        question = {
            "airport": query.pickup,
            "pickup_date": query.start.date().isoformat(),
            "pickup_time": f"{query.start:%H:%M}",
            "dropoff_date": query.end.date().isoformat(),
            "dropoff_time": f"{query.end:%H:%M}",
            "currency": "PLN",
            "user_language": "pl",
            "age": AGE,
            "residence": RESIDENCE,
            "limit": MOST,
            # It knows no bigger car, and the seats are checked again below.
            "min_seats": min(max(query.people, 2), 9),
        }
        if query.dropoff != query.pickup:
            question["dropoff_airport"] = query.dropoff
        if query.automatic:
            question["automatic"] = True
        key = tuple(question.items())
        if (saved := self._cache.get(key)) is None:
            async with self._turns:
                try:
                    async with asyncio.timeout(WAIT_SECONDS):
                        answer = await self._call("search_rentals", question)
                except TimeoutError as error:
                    raise ProviderError("Car Rental Brain nie odpowiada") from error
            self._cache.put(key, _read(answer))
            saved = self._cache.get(key)
        try:
            return pick(saved[1], query)
        except (KeyError, TypeError, ValueError) as error:
            raise ProviderError("Car Rental Brain odpowiada w nieznany sposób") from error


def _read(answer: dict[str, Any]) -> dict[str, Any]:
    # An airport that it does not know. Everything else without offers is a failure or its limit.
    if answer.get("not_found"):
        return {"offers": []}
    if not isinstance(answer.get("offers"), list):
        raise ProviderError(f"Car Rental Brain: {str(answer.get('error'))[:80]}")
    return answer


def pick(found: dict[str, Any], query: HireQuery) -> HireOffer | None:
    cars = [
        car
        for car in found["offers"]
        if car["seats"] >= query.people
        and (not query.automatic or car["transmission"] == "automatic")
    ]
    if not cars or found["currency"] != "PLN":
        return None
    # A wrong place would give a price of a car that they never get to.
    pickup = found["airport"]
    dropoff = found["dropoff_location"] if query.dropoff != query.pickup else pickup
    if f"({query.pickup})" not in pickup or f"({query.dropoff})" not in dropoff:
        return None
    # The most important first: each one chooses among the cars that the others left.
    cars = _if_any(cars, lambda car: _is_open(car, query.start) is not False)
    cars = _if_any(cars, lambda car: (car.get("rating") or 0) >= GOOD)
    cars = _if_any(cars, lambda car: query.people < FAMILY or car["car_class"] != "small")
    # Nobody knows what charging costs on the way.
    cars = _if_any(cars, lambda car: car.get("fuel_type") != "electric")
    # It says that there is a limit of kilometres and not what it is.
    cars = _if_any(cars, lambda car: car["unlimited_mileage"])
    cars.sort(key=lambda car: car["total"])
    best = cars[0]
    # The cheapest of every other class, for a bigger one or an automatic.
    classes = {car["car_class"]: _class(car) for car in reversed(cars)}
    classes.pop(best["car_class"])
    where = WHERE.get(best.get("pickup") or "")
    return HireOffer(
        provider=NAME,
        seller=best["supplier"],
        total_price=_money(best["total"]),
        currency="PLN",
        url=best["book_link"],
        name=best["car"],
        category=best["car_class"],
        automatic=best["transmission"] == "automatic",
        electric=best.get("fuel_type") == "electric",
        seats=best["seats"],
        pickup=query.pickup,
        dropoff=query.dropoff,
        pickup_place=f"{pickup}, {where}" if where else pickup,
        dropoff_place=dropoff,
        start=query.start,
        end=query.end,
        days=found["days"],
        unlimited_km=best["unlimited_mileage"],
        desk_hours=best.get("desk_hours_on_pickup_day") or None,
        desk_open=_is_open(best, query.start),
        rating=best.get("rating"),
        reviews=best.get("reviews"),
        deposit=_money(best["deposit"]) if best.get("deposit") else None,
        excess=_money(best["excess"]) if best.get("excess") else None,
        free_cancellation=bool(best.get("free_cancellation")),
        others=sorted(classes.values(), key=lambda one: one.total_price)[:OTHERS],
    )


def _if_any(
    cars: list[dict[str, Any]], suits: Callable[[dict[str, Any]], bool]
) -> list[dict[str, Any]]:
    """Only those that suit, unless that leaves nothing."""
    return [car for car in cars if suits(car)] or cars


def _is_open(car: dict[str, Any], at: datetime) -> bool | None:
    """From hours such as "00:00 – 02:00, 05:00 – 23:59" or "06:00 – 01:00". None when unknown."""
    spans = re.findall(r"(\d\d:\d\d) – (\d\d:\d\d)", car.get("desk_hours_on_pickup_day") or "")
    if not spans:
        return None
    now = f"{at:%H:%M}"
    return any(a <= now <= b if a <= b else now >= a or now <= b for a, b in spans)


def _class(car: dict[str, Any]) -> CarClass:
    return CarClass(
        name=car["car"],
        category=car["car_class"],
        automatic=car["transmission"] == "automatic",
        seats=car["seats"],
        total_price=_money(car["total"]),
        url=car["book_link"],
    )


def _money(amount: float) -> Decimal:
    return Decimal(str(amount)).quantize(Decimal("0.01"))
