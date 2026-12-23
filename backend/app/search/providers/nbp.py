"""Exchange rates of the Polish central bank, for sources that do not know złoty."""

from decimal import Decimal

import httpx

from app.search.cache import TimedCache
from app.search.providers.base import ProviderError

URL = "https://api.nbp.pl/api/exchangerates/rates/a"
KEEP_SECONDS = 6 * 3600


class Rates:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client
        self._saved = TimedCache(KEEP_SECONDS)

    async def in_pln(self, currency: str) -> Decimal:
        """How many PLN one unit costs. The bank card will use a slightly different rate."""
        if currency == "PLN":
            return Decimal(1)
        if saved := self._saved.get(currency):
            return saved[1]
        try:
            response = await self._client.get(f"{URL}/{currency}/", params={"format": "json"})
            response.raise_for_status()
            rate = Decimal(str(response.json()["rates"][0]["mid"]))
        except (httpx.HTTPError, ValueError, LookupError) as error:
            raise ProviderError("Kurs walut NBP jest niedostępny") from error
        self._saved.put(currency, rate)
        return rate
