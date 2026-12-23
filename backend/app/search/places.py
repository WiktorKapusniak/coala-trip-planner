import re
from dataclasses import dataclass
from typing import Any

import httpx

from app.search.providers.base import PlaceError, ProviderError

BASE_URL = "https://geocoding-api.open-meteo.com/v1"


@dataclass(frozen=True)
class Place:
    name: str  # English name, understood by every source
    country: str | None = None  # None when the user gave an airport code
    latitude: float | None = None
    longitude: float | None = None


class PlaceResolver:
    """Turns "Rzym" into Rome, Italy.

    Passing local names straight to Kiwi is not safe: it reads "Rzym" as Tobago.
    """

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client
        self._cache: dict[str, Place] = {}

    async def resolve(self, text: str) -> Place:
        text = text.strip()
        if re.fullmatch(r"[A-Z]{3}", text):
            return Place(name=text)
        key = text.casefold()
        if key not in self._cache:
            self._cache[key] = await self._look_up(text)
        return self._cache[key]

    async def _look_up(self, text: str) -> Place:
        found = await self._get("search", {"name": text, "count": 1, "language": "pl"})
        if not found.get("results"):
            raise PlaceError(f"Nieznane miejsce: {text}")
        city = await self._get("get", {"id": found["results"][0]["id"], "language": "en"})
        return Place(city["name"], city.get("country"), city["latitude"], city["longitude"])

    async def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        try:
            response = await self._client.get(f"{BASE_URL}/{path}", params=params)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise ProviderError("Wyszukiwarka miejsc nie odpowiada") from error
