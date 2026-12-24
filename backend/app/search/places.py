import re
import unicodedata
from dataclasses import dataclass, replace
from typing import Any

import httpx

from app.search.providers.base import PlaceError, ProviderError

BASE_URL = "https://geocoding-api.open-meteo.com/v1"

# Polish people call these airports by the name of a village or a patron.
AIRPORTS = {
    "modlin": "WMI",
    "okecie": "WAW",
    "chopina": "WAW",
    "chopin": "WAW",
    "balice": "KRK",
    "pyrzowice": "KTW",
    "rebiechowo": "GDN",
    "lawica": "POZ",
    "strachowice": "WRO",
    "jasionka": "RZE",
    "szymany": "SZY",
}
# The lookup knows some towns only under the local name.
LOCAL_NAMES = {"heraklion": "Iraklion", "palma": "Palma de Mallorca", "madera": "Funchal"}
# Big islands with one airport city: flights go to the island, but its middle has no hotels.
CENTRES = {
    "Teneryfa": "Los Cristianos",
    "Gran Canaria": "Maspalomas",
    "Majorka": "Palma de Mallorca",
}
# The sources name a few countries differently.
COUNTRY_ALIASES = {
    "czech republic": "czechia",
    "turkey": "türkiye",
    "republic of türkiye": "türkiye",
    "the netherlands": "netherlands",
}
# Official names nobody uses.
COMMON_NAMES = {
    "Iraklion": "Heraklion",
    "Zjednoczone Królestwo Wielkiej Brytanii": "Wielka Brytania",
}
# Towns, islands, continents, countries, provinces and regions. Not airports, parks or hills.
PLACE_CODES = ("PPL", "ISL", "CONT", "PCL", "ADM", "RGN", "PEN")
CITY_STATES = {"Singapur", "Monako", "Watykan", "Malta", "San Marino", "Gibraltar"}
# On a bigger island a hotel in the middle can be hours away from the airport.
SMALL_ISLAND = 150_000


@dataclass(frozen=True)
class Place:
    name: str  # English name, understood by every source
    country: str | None = None  # None when the user gave an airport code
    latitude: float | None = None
    longitude: float | None = None
    # The town whose middle this is, when the place is an island.
    centre: str | None = None


class PlaceResolver:
    """Turns "Rzym" or "Rzym, Włochy" into Rome, Italy.

    Passing local names straight to Kiwi is not safe: it reads "Rzym" as Tobago.
    """

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client
        self._cache: dict[str, Place] = {}
        self._polish: dict[tuple[str, str | None], str] = {}

    async def resolve(self, text: str) -> Place:
        text = text.strip()
        if re.fullmatch(r"[A-Z]{3}", text):
            return Place(name=text)
        words = re.findall(r"\w+", plain(text))
        if airport := next((AIRPORTS[w] for w in words if w in AIRPORTS), None):
            return Place(name=airport)
        key = text.casefold()
        if key not in self._cache:
            self._cache[key] = await self._look_up(text)
        return self._cache[key]

    async def _look_up(self, text: str) -> Place:
        name, _, country = (part.strip() for part in text.partition(","))
        name = LOCAL_NAMES.get(plain(name), name)
        answer = await self._get("search", {"name": name, "count": 50, "language": "pl"})
        chosen = choose(name, country, answer.get("results") or [])
        if chosen is None:
            raise PlaceError(f"Nieznane miejsce: {text}")
        return await self._describe(chosen)

    async def polish_name(self, city: str, country: str | None) -> str:
        """Turns "Catania", "Italy" from another source into "Katania, Włochy".

        Resolving the answer later gives the same city, under the name the source knows.
        """
        if (city, country) in self._polish:
            return self._polish[city, country]
        # Kiwi writes "Palma, Majorca" and "Zakynthos Island".
        name = city.partition(",")[0].removesuffix(" Island")
        answer = await self._get("search", {"name": name, "count": 50, "language": "en"})
        results = answer.get("results") or []
        if country:
            wanted = country_key(country)
            results = [r for r in results if country_key(r.get("country")) == wanted]
        if (chosen := choose(name, "", results)) is None:
            raise PlaceError(f"Nieznane miejsce: {city}")
        polish = await self._get("get", {"id": chosen["id"], "language": "pl"})
        place = await self._describe(polish)
        # Malta is a city and a country at once, so name it only once.
        parts = [COMMON_NAMES.get(n, n) for n in (polish["name"], polish.get("country")) if n]
        label = ", ".join(dict.fromkeys(parts))
        self._cache[label.casefold()] = replace(place, name=city)
        self._polish[city, country] = label
        return label

    async def _describe(self, found: dict[str, Any]) -> Place:
        centre = CENTRES.get(found["name"])
        if not centre and (kind := area_kind(found)):
            raise PlaceError(f"{found['name']} to {kind}, a potrzebne jest miasto")
        city = await self._get("get", {"id": found["id"], "language": "en"})
        place = Place(city["name"], city.get("country"), city["latitude"], city["longitude"])
        if centre:
            hotels = await self._look_up(f"{centre}, {found.get('country')}")
            return replace(
                place, latitude=hotels.latitude, longitude=hotels.longitude, centre=centre
            )
        return place

    async def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        try:
            response = await self._client.get(f"{BASE_URL}/{path}", params=params)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise ProviderError("Wyszukiwarka miejsc nie odpowiada") from error


def choose(name: str, country: str, results: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The lookup also returns similar names: Kosti for Kos, Mödling for Modlin."""
    results = [r for r in results if (r.get("feature_code") or "").startswith(PLACE_CODES)]
    if country:
        wanted = plain(country)
        results = [r for r in results if plain(r.get("country") or "") == wanted] or results
    exact = [r for r in results if plain(r["name"]) == plain(name)]
    if not exact:
        return results[0] if results else None
    # A foreign spelling comes first: Warszawa for Warsaw, before the Warsaws in the USA.
    first = results[0]
    if first not in exact and not plain(first["name"]).startswith(plain(name)):
        return first
    biggest = max(exact, key=lambda r: r.get("population") or 0)
    towns = [r for r in exact if r.get("country") == biggest.get("country") and _is_town(r)]
    # Rhodes is an island and a town, and the town is the useful one.
    return max(towns, key=lambda r: r.get("population") or 0) if towns else biggest


def area_kind(place: dict[str, Any]) -> str | None:
    """Continents, countries and big islands have a centre, but nobody wants a hotel there."""
    code = place.get("feature_code") or ""
    if place["name"] in CITY_STATES:
        return None
    if code == "CONT":
        return "kontynent"
    if code.startswith("PCL"):
        return "kraj"
    if code.startswith("ISL"):
        return "duża wyspa" if (place.get("population") or 0) > SMALL_ISLAND else None
    return "region" if code.startswith(("ADM", "RGN", "PEN")) else None


def _is_town(place: dict[str, Any]) -> bool:
    return (place.get("feature_code") or "").startswith("PPL")


def country_key(name: str | None) -> str:
    key = (name or "").casefold()
    return COUNTRY_ALIASES.get(key, key)


def plain(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text.casefold().replace("ł", "l"))
    return "".join(c for c in folded if not unicodedata.combining(c)).strip()
