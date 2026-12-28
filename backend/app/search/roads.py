"""What a whole trip by car costs: the fuel, the motorways and the vignettes."""

import asyncio
import logging
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise

from app.search.airports import located
from app.search.places import Place, PlaceResolver
from app.search.providers.base import ProviderError
from app.search.providers.nbp import Rates
from app.search.providers.openvan import NAME, PAGE, SELLER, OpenVan, Toll, Tolls, Vignette
from app.search.schemas import RoadFee, RoadLeg, RoadOffer, RoadQuery, Vehicle
from app.search.towns import Halts, on_the_way

COUNTRIES = {
    "AD": "Andora",
    "AL": "Albania",
    "AT": "Austria",
    "BA": "Bośnia i Hercegowina",
    "BE": "Belgia",
    "BG": "Bułgaria",
    "BY": "Białoruś",
    "CH": "Szwajcaria",
    "CY": "Cypr",
    "CZ": "Czechy",
    "DE": "Niemcy",
    "DK": "Dania",
    "EE": "Estonia",
    "ES": "Hiszpania",
    "FI": "Finlandia",
    "FR": "Francja",
    "GB": "Wielka Brytania",
    "GR": "Grecja",
    "HR": "Chorwacja",
    "HU": "Węgry",
    "IE": "Irlandia",
    "IS": "Islandia",
    "IT": "Włochy",
    "LI": "Liechtenstein",
    "LT": "Litwa",
    "LU": "Luksemburg",
    "LV": "Łotwa",
    "MC": "Monako",
    "MD": "Mołdawia",
    "ME": "Czarnogóra",
    "MK": "Macedonia Północna",
    "MT": "Malta",
    "NL": "Holandia",
    "NO": "Norwegia",
    "PL": "Polska",
    "PT": "Portugalia",
    "RO": "Rumunia",
    "RS": "Serbia",
    "SE": "Szwecja",
    "SI": "Słowenia",
    "SK": "Słowacja",
    "SM": "San Marino",
    "TR": "Turcja",
    "UA": "Ukraina",
    "XK": "Kosowo",
}
GROSZ = Decimal("0.01")
# Minutes of driving that are enough for one day.
LONG_DAY = 9 * 60
# The towns on the way are only a help, so nobody waits long for them.
HALTS_SECONDS = 12
# Nobody should be sent through these on the way somewhere else.
AVOIDED = {"BY": "Belarus", "RU": "Russia", "UA": "Ukraine"}

log = logging.getLogger(__name__)


class RoadSearch:
    def __init__(self, places: PlaceResolver, source: OpenVan, rates: Rates) -> None:
        self._places, self._source, self._rates = places, source, rates

    async def search(self, query: RoadQuery) -> RoadOffer:
        """Raises ProviderError when the way itself is not known. Without the tolls the offer says
        that they could not be checked."""
        towns = [query.home, *query.stops, query.home] if query.home else query.stops
        places = [await self._places.resolve(town) for town in towns]
        ends = list(pairwise(places))
        drives, tolls = await asyncio.gather(
            asyncio.gather(
                *(self._source.drive(a, b, query.fuel, query.consumption) for a, b in ends)
            ),
            asyncio.gather(*(self._tolls(a, b, query.vehicle) for a, b in ends)),
        )
        rate = await self._rates.in_pln("EUR") if any(t.items for t in tolls) else Decimal(1)
        # A longer drive goes on the next day, and nobody knows in which country.
        days = [
            [day, day + timedelta(days=1)] if drive.minutes > LONG_DAY else [day]
            for day, drive in zip(query.days, drives, strict=True)
        ]
        # A hired car has the vignette of the country it comes from.
        paid = None if query.home else query.stops[0].rpartition(", ")[2]
        fees = add_fees(tolls, days, rate, paid)
        legs = [
            RoadLeg(start=a, end=b, day=day, km=drive.km, minutes=drive.minutes)
            for (a, b), day, drive in zip(pairwise(towns), query.days, drives, strict=True)
        ]
        fuel = sum((drive.fuel_price for drive in drives), Decimal()).quantize(GROSZ)
        return RoadOffer(
            provider=NAME,
            seller=SELLER,
            total_price=fuel + sum((fee.total_price for fee in fees), Decimal()),
            currency="PLN",
            url=PAGE,
            legs=legs,
            from_home=query.home is not None,
            vehicle=query.vehicle,
            fuel=query.fuel,
            consumption=query.consumption,
            litres=round(sum(drive.litres for drive in drives)),
            fuel_price=fuel,
            fees=fees,
            countries=_names(code for drive in drives for code in drive.countries),
            fees_missing=any(t.partial for t in tolls),
            unchecked=_names(code for t in tolls for code in t.unchecked),
        )

    async def halts(self, road: RoadOffer, leg: RoadLeg, nights: int, count: int) -> list[Halts]:
        """Up to `count` rows of towns that divide a long drive, the best first. Each asks OpenVan
        about every part of it, and one that is not known in time is left out. Raises ProviderError
        when none is known."""
        start, end = [await self._places.resolve(town) for town in (leg.start, leg.end)]

        async def drives(towns: tuple[Place, ...]) -> Halts:
            ways = pairwise([start, *towns, end])
            found = await asyncio.gather(
                *(self._source.drive(a, b, road.fuel, road.consumption) for a, b in ways)
            )
            names = [f"{town.name}, {town.country}" for town in towns]
            crossed = {AVOIDED.get(code) for drive in found for code in drive.countries} - {None}
            if crossed - {start.country, end.country}:
                raise ProviderError(f"Droga prowadzi przez {crossed}")
            return Halts(names, [drive.minutes for drive in found])

        rows = on_the_way(located(start), located(end), nights, count)
        answers = await asyncio.gather(
            *(asyncio.wait_for(drives(row), HALTS_SECONDS) for row in rows), return_exceptions=True
        )
        for row, answer in zip(rows, answers, strict=True):
            if isinstance(answer, ProviderError | TimeoutError):
                log.warning("No way through %s: %r", [town.name for town in row], answer)
            elif isinstance(answer, BaseException):
                raise answer
        known = [answer for answer in answers if isinstance(answer, Halts)]
        if rows and not known:
            raise ProviderError("Nie udało się sprawdzić drogi przez żadne z miast") from answers[0]
        return known

    async def _tolls(self, start: Place, end: Place, vehicle: Vehicle) -> Tolls:
        try:
            return await self._source.tolls(start, end, vehicle)
        except ProviderError:
            return Tolls(items=[], partial=True)


def add_fees(
    tolls: Sequence[Tolls], days: Sequence[list[date]], rate: Decimal, paid: str | None = None
) -> list[RoadFee]:
    """One line for each kind of fee on the whole trip. A vignette lasts for some days, so the way
    back often needs no second one. `paid` is a country, in Polish, whose vignette they have."""
    sums: dict[tuple[str, str], RoadFee] = {}
    entered: dict[str, set[date]] = {}
    offers: dict[str, Toll] = {}
    for found, dates in zip(tolls, days, strict=True):
        for toll in found.items:
            if toll.vignettes and _name(toll.country) == paid:
                continue
            if toll.vignettes:
                entered.setdefault(toll.country, set()).update(dates)
                offers[toll.country] = toll
                continue
            country = _name(toll.country)
            # Some objects have a name only in Russian.
            named = toll.name if toll.name and not re.search(r"[а-яё]", toll.name, re.I) else None
            name = named or (
                f"Autostrady, {country}" if toll.name is None else f"Opłata, {country}"
            )
            fee = sums.setdefault(
                (toll.country, name), RoadFee(name=name, total_price=Decimal(), url=toll.url)
            )
            fee.total_price += toll.price * rate
    fees = []
    for code, dates in entered.items():
        picked = cheapest_vignettes(dates, offers[code].vignettes)
        lengths = " + ".join(
            (f"{count} × " if count > 1 else "") + (f"{length} dni" if length > 1 else "1 dzień")
            for length, count in Counter(v.days for v in picked).items()
        )
        price = sum((v.price for v in picked), Decimal()) * rate
        name = f"Winieta, {_name(code)}, {lengths}"
        fees.append(RoadFee(name=name, total_price=price, url=offers[code].url))
    fees += sums.values()
    for fee in fees:
        fee.total_price = fee.total_price.quantize(GROSZ)
    return sorted((f for f in fees if f.total_price >= 1), key=lambda f: -f.total_price)


def cheapest_vignettes(days: Iterable[date], offers: Sequence[Vignette]) -> list[Vignette]:
    """The cheapest set that holds on every day they drive there."""
    left = sorted(days)
    best: dict[int, tuple[Decimal, list[Vignette]]] = {len(left): (Decimal(), [])}
    for first in reversed(range(len(left))):
        options = []
        for offer in offers:
            end = left[first] + timedelta(days=offer.days)
            after = next((i for i in range(first, len(left)) if left[i] >= end), len(left))
            price, rest = best[after]
            options.append((offer.price + price, [offer, *rest]))
        best[first] = min(options, key=lambda option: (option[0], len(option[1])))
    return best[0][1]


def _names(codes: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(map(_name, codes)))


def _name(code: str) -> str:
    return COUNTRIES.get(code, code)
