"""Campsites for a camper, from BuscaTuCamping or, where it knows none, from OpenStreetMap.

Neither of them sells a night, so the price is an estimate and says so: the average of the country,
less out of the season, more with five stars, half of it for a mere place to stop. A price "from" is
the lowest one of the year, so it only keeps the estimate from being too low.
"""

import logging
import re
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from functools import partial
from typing import Any
from urllib.parse import urlencode

import httpx

from app.search.places import Place, country_key
from app.search.providers.base import ProviderError, ToolCaller
from app.search.providers.beaches import distance
from app.search.providers.nbp import Rates
from app.search.providers.overpass import ask_overpass
from app.search.schemas import StayOffer, StayQuery

GUIDE, MAP, NOBODY = "buscatucamping", "openstreetmap", "to_find"
# The countries that the guide knows, as `country_key` writes them.
IN_GUIDE = {
    "andorra",
    "france",
    "germany",
    "italy",
    "morocco",
    "portugal",
    "spain",
    "switzerland",
}
# EUR for a night of two adults and a child in the high season of 2026, by PiNCAMP:
# https://urlaubszeit.de/camping/camping-kosten-europa/. Czechia, Poland and Slovenia, which are not
# there, by ACSI for a family of four: https://www.promobil.de/uebernachtungstipps/camping-2026-wo-sie-sparen-und-wo-sie-fast-80-pro-nacht-zahlen/
A_NIGHT = {
    "austria": 56,
    "croatia": 73,
    "czechia": 29,
    "denmark": 51,
    "france": 46,
    "germany": 41,
    "italy": 63,
    "netherlands": 43,
    "norway": 38,
    "poland": 24,
    "slovenia": 60,
    "spain": 58,
    "sweden": 40,
    "switzerland": 61,
    "united kingdom": 53,
}
IN_EUROPE = 49
# How much of it goes away out of the high season, and a night with five stars in EUR, both by
# https://www.pincamp.de/unternehmen/camping-statistik/grosser-pincamp-preisvergleich-europa/
OUT_OF_SEASON = {
    "austria": Decimal("0.20"),
    "croatia": Decimal("0.53"),
    "germany": Decimal("0.11"),
    "italy": Decimal("0.38"),
    "spain": Decimal("0.38"),
}
USUALLY_OFF = Decimal("0.29")
FIVE_STARS = {"austria": 92, "croatia": 95, "germany": 57, "italy": 91, "spain": 98}
FIVE_STARS_MORE = Decimal("1.5")
HIGH_SEASON = (7, 8)
# A guess: there are no averages of such places, and those in German lists cost 9 to 25 EUR.
STOPOVER = Decimal("0.5")
STOPOVERS = re.compile(
    r"\b(area (di )?sosta|sosta camper|(wohnmobil)?stellplatz|wohnmobil(park|hafen)\w*|camper ?stop"
    r"|aires? (de )?(camping|services?|autocaravanas?)|[aá]rea (de )?autocaravanas?|parking)\b",
    re.I,
)
# "Camping Aire Libre" is a full campsite, and "aire de camping-car" is not.
FULL = re.compile(r"\bcamping(?![- ]?cars?\b)", re.I)
RADIUS_KM = 30
MOST = 20
QUERY = (
    '[out:json][timeout:10];nwr[tourism~"^(camp_site|caravan_site)$"][name]'
    "(around:{radius},{lat},{lon});out center tags 150;"
)
# The best news about the season first.
SEASON = {
    "abierto": "Otwarty w tym terminie",
    "consultar": "Zapytaj, czy wtedy działa",
    "desconocido": "Zapytaj, czy wtedy działa",
}
OPEN = "abierto"
# The map is often busy. The price does not need it, so nobody has to wait a minute for it.
ROUNDS = 2

Price = Callable[..., Decimal]

log = logging.getLogger(__name__)


class Campsites:
    def __init__(
        self,
        client: httpx.AsyncClient,
        rates: Rates,
        guide: ToolCaller | None = None,
        pause: float = 1.5,
    ) -> None:
        self._client, self._rates, self._guide, self._pause = client, rates, guide, pause

    async def search(self, query: StayQuery, place: Place) -> list[StayOffer]:
        """The open and the nearest ones first. When nobody answers, one that they have to find
        themselves: the price is the same, and a route should not fail because of one town."""
        if place.latitude is None or place.longitude is None:
            raise ProviderError("Nie wiem, gdzie szukać kempingów")
        country = country_key(place.country)
        found: list[StayOffer] = []
        price = partial(_price, country, query, await self._rates.in_pln("EUR"))
        shared = {
            "price_estimated": True,
            "currency": "PLN",
            "stay_type": "campsite",
            "check_in": query.check_in,
            "check_out": query.check_out,
        }
        if self._guide and country in IN_GUIDE:
            try:
                found = await self._from_guide(query, place, price, shared)
            except ProviderError as error:
                log.warning("The guide of campsites does not answer: %s", error)
        try:
            return found or await self._from_map(place, price, shared)
        except ProviderError as error:
            log.warning("Nobody knows the campsites near %s now: %s", place.name, error)
            return [_to_find(place, shared | {"total_price": price()})]

    async def _from_guide(
        self, query: StayQuery, place: Place, price: Price, shared: dict[str, Any]
    ) -> list[StayOffer]:
        question = {
            "lat": place.latitude,
            "lng": place.longitude,
            "fecha": query.check_in.isoformat(),
            "radio_km": RADIUS_KM,
            "autocaravana": True,
            "limite": MOST,
        }
        answer = await self._guide("campings_cerca", question)
        try:
            # The closed ones are not in the answer. A strange word means that nobody knows.
            sites = sorted(
                answer["campings"], key=lambda s: (s.get("temporada") != OPEN, s["distancia_km"])
            )
            return [
                StayOffer(
                    **shared,
                    total_price=price(
                        stopover=_is_named_stopover(site["nombre"]),
                        least=_lowest(site.get("precio_desde")),
                    ),
                    stopover=_is_named_stopover(site["nombre"]),
                    provider=GUIDE,
                    seller="BuscaTuCamping",
                    url=site["url"],
                    name=site["nombre"],
                    latitude=site["lat"],
                    longitude=site["lng"],
                    amenities=["Serwis dla kamperów"]
                    + (["Można z psem"] if site.get("admite_perros") else []),
                    conditions=[
                        SEASON.get(site.get("temporada"), SEASON["desconocido"]),
                        *_from_price(site.get("precio_desde")),
                    ],
                )
                for site in sites
            ]
        except (KeyError, TypeError, ValueError) as error:
            raise ProviderError("BuscaTuCamping odpowiada w nieznany sposób") from error

    async def _from_map(
        self, place: Place, price: Price, shared: dict[str, Any]
    ) -> list[StayOffer]:
        here = place.latitude, place.longitude
        query = QUERY.format(radius=RADIUS_KM * 1000, lat=here[0], lon=here[1])
        elements = await ask_overpass(
            self._client, query, self._pause, "Mapa kempingów chwilowo nie odpowiada", ROUNDS
        )
        sites = []
        for element in elements:
            tags, middle = element["tags"], element.get("center", element)
            if "no" in (tags.get("caravans"), tags.get("motorhome")) or _is_closed(tags):
                continue
            point = middle["lat"], middle["lon"]
            sites.append((distance(here, point), point, element, tags))
        sites.sort(key=lambda site: site[0])
        return [
            StayOffer(
                **shared,
                total_price=price(stars=_stars(tags), stopover=_is_stopover(tags)),
                stopover=_is_stopover(tags),
                provider=MAP,
                seller="© OpenStreetMap",
                url=_page(element),
                name=tags["name"],
                stars=_stars(tags),
                latitude=point[0],
                longitude=point[1],
                amenities=[
                    text
                    for key, text in (
                        ("power_supply", "Prąd"),
                        ("sanitary_dump_station", "Serwis dla kamperów"),
                        ("swimming_pool", "Basen"),
                    )
                    if tags.get(key, "no") != "no"
                ],
                conditions=[SEASON["desconocido"]],
            )
            for _, point, element, tags in sites[:MOST]
        ]


def _price(
    country: str,
    query: StayQuery,
    rate: Decimal,
    stars: int | None = None,
    stopover: bool = False,
    least: Decimal | None = None,
) -> Decimal:
    """For all nights in PLN. The season of every night counts, not only of the first one."""
    night = Decimal(A_NIGHT.get(country, IN_EUROPE))
    if stopover:
        night *= STOPOVER
    elif stars == 5:
        night = Decimal(FIVE_STARS.get(country, night * FIVE_STARS_MORE))
    low = max(night * (1 - OUT_OF_SEASON.get(country, USUALLY_OFF)), least or 0)
    days = (query.check_in + timedelta(days=n) for n in range(query.nights))
    nights = (max(night, low) if day.month in HIGH_SEASON else low for day in days)
    return (sum(nights, Decimal()) * rate).quantize(Decimal(1))


def _to_find(place: Place, shared: dict[str, Any]) -> StayOffer:
    question = {
        "api": 1,
        "query": "camping near " + ", ".join(filter(None, (place.name, place.country))),
    }
    return StayOffer(
        **shared,
        provider=NOBODY,
        seller="Mapy Google",
        url=f"https://www.google.com/maps/search/?{urlencode(question)}",
        name="Kemping do wybrania",
        conditions=["Lista kempingów nie odpowiada, wybierz go na mapie"],
    )


def _from_price(text: str | None) -> list[str]:
    """ "Desde 37 €/noche" is the lowest price of the year."""
    lowest = _lowest(text)
    return [f"Ceny od {str(lowest).replace('.', ',')} € za noc"] if lowest else []


def _lowest(text: str | None) -> Decimal | None:
    amount = (text or "").removeprefix("Desde ").removesuffix(" €/noche").replace(",", ".")
    return Decimal(amount) if re.fullmatch(r"\d+(\.\d+)?", amount) else None


def _is_stopover(tags: dict[str, str]) -> bool:
    if FULL.search(tags["name"]):
        return False
    return tags.get("tourism") == "caravan_site" or _is_named_stopover(tags["name"])


def _is_named_stopover(name: str) -> bool:
    return bool(STOPOVERS.search(name)) and not FULL.search(name)


def _is_closed(tags: dict[str, str]) -> bool:
    """For members or scouts, or a place in the forest without a road."""
    return (
        tags.get("access") in ("private", "no")
        or tags.get("group_only") == "yes"
        or tags.get("backcountry") == "yes"
    )


def _page(element: dict[str, Any]) -> str:
    """Their own page. Anybody can write on the map, so only a normal address will do."""
    site = element["tags"].get("website") or element["tags"].get("contact:website") or ""
    if site.startswith(("https://", "http://")):
        return site
    return f"https://www.openstreetmap.org/{element['type']}/{element['id']}"


def _stars(tags: dict[str, str]) -> int | None:
    stars = tags.get("stars", "")[:1]
    return int(stars) if stars in ("1", "2", "3", "4", "5") else None
