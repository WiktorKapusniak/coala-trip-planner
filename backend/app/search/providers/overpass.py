"""Questions to OpenStreetMap. Free and without a key, but the servers are often busy."""

import asyncio
import logging
from typing import Any

import httpx

from app.search.providers.base import ProviderError

# The same data on two public servers. When the first one is busy, the other usually is not.
SERVERS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
)
ROUNDS = 4
# The servers refuse a client without a name.
HEADERS = {"User-Agent": "travel-app/1.0"}

log = logging.getLogger(__name__)


async def ask_overpass(
    client: httpx.AsyncClient, query: str, pause: float, problem: str, rounds: int = ROUNDS
) -> list[dict[str, Any]]:
    """The elements on the map. A busy server refuses at once and may agree a moment later. Raises
    ProviderError with `problem` when none of them does."""
    for number, server in enumerate(SERVERS * rounds):
        if number:
            await asyncio.sleep(pause)
        try:
            response = await client.post(server, data={"data": query}, headers=HEADERS, timeout=6)
            response.raise_for_status()
            return response.json()["elements"]
        except (httpx.HTTPError, ValueError, KeyError) as error:
            log.info("%s does not answer: %s", server, type(error).__name__)
    raise ProviderError(problem)
