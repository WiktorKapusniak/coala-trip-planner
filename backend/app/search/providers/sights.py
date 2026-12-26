"""When museums and other sights are open, from OpenStreetMap through Nominatim. Free, no key."""

import asyncio
import logging
import time

import httpx
from pydantic import BaseModel

URL = "https://nominatim.openstreetmap.org/search"
# The rules of the service: a client with a name and at most one question a second for the whole
# app. https://operations.osmfoundation.org/policies/nominatim/
HEADERS = {"User-Agent": "travel-app/1.0"}
PAUSE = 1.1
TIMEOUT = 6

log = logging.getLogger(__name__)


class Sight(BaseModel):
    # As written on the map, such as "Mo off; Tu-Su 11:00-17:00".
    hours: str | None = None
    # Two letters, needed for the public holidays.
    country: str | None = None


class Sights:
    def __init__(self, client: httpx.AsyncClient, pause: float = PAUSE) -> None:
        self._client, self._pause = client, pause
        self._turn = asyncio.Lock()
        self._last = 0.0
        # Opening hours change a few times a year, so an answer is good until the app restarts.
        self._known: dict[str, Sight] = {}

    async def find(self, name: str, town: str) -> Sight:
        """Empty when nobody knows: a plan must not fail because a map does not answer."""
        question = f"{name}, {town}"
        if question in self._known:
            return self._known[question]
        async with self._turn:
            await asyncio.sleep(max(0, self._last + self._pause - time.monotonic()))
            self._last = time.monotonic()
            try:
                sight = await self._ask(question)
            except (httpx.HTTPError, ValueError) as error:
                log.warning("Opening hours of a sight failed: %s", type(error).__name__)
                return Sight()
        self._known[question] = sight
        return sight

    async def _ask(self, question: str) -> Sight:
        params = {
            "q": question,
            "format": "jsonv2",
            "extratags": 1,
            "addressdetails": 1,
            "limit": 1,
        }
        response = await self._client.get(URL, params=params, headers=HEADERS, timeout=TIMEOUT)
        response.raise_for_status()
        found = next(iter(response.json()), None)
        if found is None:
            return Sight()
        country = (found.get("address") or {}).get("country_code")
        hours = (found.get("extratags") or {}).get("opening_hours")
        return Sight(hours=hours, country=country and country.upper())
