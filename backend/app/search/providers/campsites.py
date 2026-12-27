"""Campsites for a camper, from BuscaTuCamping or, where it knows none, from OpenStreetMap.

Neither of them sells a night, so the price is the average of the country and says so. A price
"from" is a note only: it is the lowest one of the year, and a sum of such prices would be too low.
"""

import logging
from decimal import Decimal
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
# https://urlaubszeit.de/camping/camping-kosten-europa/. Out of the season it is less.
A_NIGHT = {
    "austria": 56,
    "croatia": 73,
    "denmark": 51,
    "france": 46,
    "germany": 41,
    "italy": 63,
    "netherlands": 43,
    "norway": 38,
    "spain": 58,
    "sweden": 40,
    "switzerland": 61,
    "united kingdom": 53,
}
IN_EUROPE = 49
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
        rate = await self._rates.in_pln("EUR")
        price = (A_NIGHT.get(country, IN_EUROPE) * query.nights * rate).quantize(Decimal(1))
        shared = {
            "total_price": price,
            "price_estimated": True,
            "currency": "PLN",
            "stay_type": "campsite",
            "check_in": query.check_in,
            "check_out": query.check_out,
        }
        if self._guide and country in IN_GUIDE:
            try:
                found = await self._from_guide(query, place, shared)
            except ProviderError as error:
                log.warning("The guide of campsites does not answer: %s", error)
        try:
            return found or await self._from_map(place, shared)
        except ProviderError as error:
            log.warning("Nobody knows the campsites near %s now: %s", place.name, error)
            return [_to_find(place, shared)]

    async def _from_guide(
        self, query: StayQuery, place: Place, shared: dict[str, Any]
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

    async def _from_map(self, place: Place, shared: dict[str, Any]) -> list[StayOffer]:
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
    amount = (text or "").removeprefix("Desde ").removesuffix(" €/noche")
    return [f"Ceny od {amount} € za noc"] if amount.replace(",", "").isdigit() else []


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
