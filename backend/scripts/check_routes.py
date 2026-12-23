"""Runs ten real searches and prints the cheapest results next to each other.

Usage: uv run python -m scripts.check_routes
Prices are live, so use it to compare with a manual search, not as an automatic test.
"""

import asyncio
import time
from datetime import date, timedelta

import httpx

from app.config import settings
from app.main import open_engine
from app.search.engine import SearchEngine
from app.search.providers.base import ProviderError
from app.search.schemas import FlightQuery, TripQuery

ROUTES = [
    ("Warszawa", "Rzym"),
    ("Warszawa", "Barcelona"),
    ("Kraków", "Londyn"),
    ("Gdańsk", "Ateny"),
    ("Wrocław", "Split"),
    ("Poznań", "Paryż"),
    ("Katowice", "Malaga"),
    ("Warszawa", "Lizbona"),
    ("Kraków", "Neapol"),
    ("Warszawa", "Tokio"),
]


async def check(engine: SearchEngine, origin: str, destination: str, start: date) -> str:
    flight = FlightQuery(
        origins=[origin],
        destination=destination,
        departure_date=start,
        return_date=start + timedelta(days=7),
        flex_days=3,
        adults=2,
    )
    clock = time.monotonic()
    try:
        exact, trips = await asyncio.gather(
            engine.flights(flight.model_copy(update={"flex_days": 0})),
            engine.trips(TripQuery(flight=flight, min_rating="7.0")),
        )
    except ProviderError as error:
        return f"{origin} – {destination}: FAILED: {error}"
    lines = [f"{origin} – {destination} ({time.monotonic() - clock:.0f} s)"]
    if exact.offers:
        offer = exact.offers[0]
        path = " / ".join(
            "-".join(s.flight_number for s in leg) for leg in (offer.outbound, offer.inbound)
        )
        lines.append(f"  flight on exact dates: {offer.total_price} {offer.currency}  {path}")
    for option in trips.options[:2]:
        stay = option.stay
        lines.append(
            f"  trip {stay.check_in} – {stay.check_out}: {option.total_price} {option.currency}"
            f" = flight {option.flight.total_price} + {stay.name} {stay.total_price}"
            f" ({stay.seller}, {stay.rating})"
        )
    lines += [f"  ! {w}" for w in dict.fromkeys(exact.warnings + trips.warnings)]
    return "\n".join(lines)


async def main() -> None:
    start = date.today() + timedelta(days=136)
    limit = asyncio.Semaphore(3)

    async with (
        httpx.AsyncClient(timeout=settings.provider_timeout_seconds) as client,
        open_engine(settings, client) as engine,
    ):

        async def guarded(route: tuple[str, str]) -> None:
            async with limit:
                print(await check(engine, *route, start), flush=True)

        await asyncio.gather(*(guarded(route) for route in ROUTES))


if __name__ == "__main__":
    asyncio.run(main())
