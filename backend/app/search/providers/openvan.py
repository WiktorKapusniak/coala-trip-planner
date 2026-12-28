"""Kilometres, time, fuel and tolls of a way by car, from https://openvan.camp (CC BY 4.0).

No key. The licence wants a visible link to the site next to the data. It allows 30 questions a
minute about the way and 20 about the tolls, so both directions share one answer.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import Any

import httpx
from pydantic import BaseModel

from app.search.airports import located
from app.search.cache import TimedCache
from app.search.places import Place
from app.search.providers.base import ProviderError
from app.search.schemas import Fuel, Vehicle

NAME = "openvan"
SELLER = "OpenVan.camp"
PAGE = "https://openvan.camp/"
API = "https://openvan.camp/api"
# The prices of fuel change every day.
KEEP_SECONDS = 6 * 3600
FUELS = {"petrol": "gasoline", "diesel": "diesel", "lpg": "lpg"}
CLASSES: dict[Vehicle, str] = {"car": "car", "camper": "van"}
# A country behind the sea. Without a ferry, a bridge or a tunnel on the list something is missing.
ISLANDS = {"CY", "GB", "IE", "IS", "MT"}
CROSSINGS = {"ferry", "bridge", "tunnel"}

log = logging.getLogger(__name__)


class Drive(BaseModel):
    """The way between two towns. The money is in PLN."""

    km: int
    minutes: int
    litres: Decimal
    fuel_price: Decimal
    # Codes of the countries on the way.
    countries: list[str]


class Vignette(BaseModel):
    days: int
    price: Decimal  # EUR


class Toll(BaseModel):
    country: str
    price: Decimal  # EUR
    # None for the motorways of a country, which are paid by the kilometre.
    name: str | None = None
    # Ways to buy the right to use the motorways for some days. The price above is then zero.
    vignettes: list[Vignette] = []
    url: str | None = None


class Tolls(BaseModel):
    items: list[Toll]
    # Something on the way could not be checked, in these countries when the source names them.
    partial: bool = False
    unchecked: list[str] = []


class OpenVan:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client
        self._saved = TimedCache(KEEP_SECONDS, size=1000)
        self._running: dict[tuple[Any, ...], asyncio.Task[Any]] = {}

    async def drive(self, start: Place, end: Place, fuel: Fuel, consumption: float) -> Drive:
        ends = _ends(start, end)

        async def ask() -> Drive:
            question = {
                "waypoints": ends,
                "cons": consumption,
                "fuel": FUELS[fuel],
                "currency": "PLN",
            }
            data = await self._get("POST", "route-cost", json=question)
            # Then the kilometres are only guessed from the map.
            if data.get("degraded"):
                raise ProviderError("OpenVan nie zna teraz tej drogi")
            return Drive(
                km=data["distance_km"],
                minutes=round(data["duration_sec"] / 300) * 5,
                litres=Decimal(str(data["liters"])),
                fuel_price=Decimal(str(data["fuel_cost"])),
                countries=[country["cc"] for country in data["per_country"]],
            )

        return await self._once(("drive", *ends, fuel, consumption), ask)

    async def tolls(self, start: Place, end: Place, vehicle: Vehicle = "car") -> Tolls:
        ends = _ends(start, end)

        async def ask() -> Tolls:
            found = await self._tolls(ends, vehicle)
            if found.partial:
                # It sometimes knows the tolls of the same road only in the other direction.
                back = await self._tolls(ends[::-1], vehicle)
                found = min(found, back, key=lambda t: (t.partial, len(t.unchecked)))
            return found

        return await self._once(("tolls", *ends, vehicle), ask)

    async def _tolls(self, ends: list[str], vehicle: Vehicle) -> Tolls:
        params = {"waypoints": "|".join(ends), "vehicle_class": CLASSES[vehicle]}
        return read_tolls(await self._get("GET", "tolls/route", params=params))

    async def _once[T](self, key: tuple[Any, ...], ask: Callable[[], Awaitable[T]]) -> T:
        """Three variants of a trip ask about the same road at the same moment."""
        if saved := self._saved.get(key):
            return saved[1]

        async def answer() -> T:
            try:
                found = await ask()
            except (KeyError, TypeError, ValueError, ArithmeticError) as error:
                raise ProviderError("OpenVan odpowiada w nieznany sposób") from error
            self._saved.put(key, found)
            return found

        if key not in self._running:
            task = self._running[key] = asyncio.create_task(answer())
            task.add_done_callback(lambda _: self._running.pop(key, None))
            task.add_done_callback(_note_failure)
        return await asyncio.shield(self._running[key])

    async def _get(self, method: str, path: str, **question: Any) -> dict[str, Any]:
        try:
            response = await self._client.request(method, f"{API}/{path}", **question)
            data = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise ProviderError("OpenVan nie odpowiada") from error
        if response.status_code != 200 or "error" in data:
            raise ProviderError("OpenVan nie zna tej drogi albo chwilowo nie odpowiada")
        return data


def read_tolls(data: dict[str, Any]) -> Tolls:
    items, by_km = [], {}
    crossed = False
    for item in data["items"]:
        country, about = item["country"], item.get("meta") or {}
        price, page = Decimal(str(item["amount_eur"])), item.get("source_url")
        if item["type"] == "vignette":
            options = about.get("options") or [{**about, "amount_eur": price}]
            items.append(
                Toll(
                    country=country,
                    price=Decimal(),
                    vignettes=[
                        Vignette(days=o["valid_days"], price=Decimal(str(o["amount_eur"])))
                        for o in options
                    ],
                    url=about.get("buy_url") or page,
                )
            )
        elif item["type"] == "object":
            crossed = crossed or about.get("kind") in CROSSINGS
            items.append(Toll(country=country, price=price, name=about.get("name"), url=page))
        else:
            # A motorway comes in a dozen pieces, and only their sum says something.
            toll = by_km.setdefault(country, Toll(country=country, price=Decimal(), url=page))
            toll.price += price
    countries = data.get("route_countries") or []
    overseas = ISLANDS & set(countries) if len(countries) > 1 and not crossed else set()
    unchecked = [*(data.get("unknown_countries") or []), *(data.get("unchecked_countries") or [])]
    return Tolls(
        items=[*items, *by_km.values()],
        partial=bool(data.get("partial") or overseas),
        unchecked=sorted({*unchecked, *overseas}),
    )


def _note_failure(task: asyncio.Task[Any]) -> None:
    """Whoever stopped waiting will not read the error, and asyncio would log its long trace."""
    if not task.cancelled() and (error := task.exception()):
        log.info("A question to OpenVan failed: %r", error)


def _ends(start: Place, end: Place) -> list[str]:
    places = sorted(map(located, (start, end)), key=lambda p: (p.latitude or 0, p.longitude or 0))
    if any(p.latitude is None or p.longitude is None for p in places):
        raise ProviderError("Nie wiem, gdzie na mapie jest jedno z miejsc")
    return [f"{p.latitude:.3f},{p.longitude:.3f}" for p in places]
