"""Asks every free source one question that always has an answer, and says which ones broke.

Usage: uv run python -m scripts.check_sources
GitHub runs it every day, see .github/workflows/sources.yml. SerpApi is left out, because its
questions are counted, and Unsplash, because it needs a key. A source that answers with nothing is
broken too: that is how a changed address or a new format looks from here.
"""

import asyncio
import sys
from collections.abc import Awaitable, Callable, Sized
from datetime import date, datetime, time, timedelta

import httpx

from app.config import Settings
from app.photos.commons import CommonsPhotos
from app.photos.schemas import Subject
from app.search.places import Place, PlaceResolver
from app.search.providers.base import ProviderError
from app.search.providers.beaches import Beaches
from app.search.providers.campsites import GUIDE, Campsites
from app.search.providers.car_rental_brain import CarRentalBrain
from app.search.providers.ferryhopper import Ferries
from app.search.providers.kiwi import KiwiFlights
from app.search.providers.mcp_tools import McpToolCaller
from app.search.providers.nbp import Rates
from app.search.providers.openfootball import Fixtures
from app.search.providers.openvan import OpenVan
from app.search.providers.sights import Sights
from app.search.providers.skiplagged import SkiplaggedFlights
from app.search.providers.tourradar import TourRadarTours
from app.search.providers.trivago import TrivagoStays
from app.search.providers.viator import ViatorTours
from app.search.providers.virail import Virail
from app.search.schemas import FlightQuery, HireQuery, RideQuery, StayQuery, TourQuery

type Question = Callable[[], Awaitable[object]]

# Names as PlaceResolver gives them.
WARSAW = Place("Warsaw", "Poland", latitude=52.23, longitude=21.01)
BARCELONA = Place("Barcelona", "Spain", latitude=41.39, longitude=2.17)
SECONDS = 90
# A source that was only busy answers after a minute.
PAUSE_SECONDS = 60


async def problem_of(ask: Question) -> str | None:
    """None when the source works."""
    try:
        async with asyncio.timeout(SECONDS):
            found = await ask()
    except TimeoutError:
        return f"no answer in {SECONDS} s"
    except (ProviderError, httpx.HTTPError) as error:
        return f"{type(error).__name__}: {error}"
    except Exception as error:  # A new format may break the reading in any way.
        return f"cannot read the answer, {type(error).__name__}: {error}"
    empty = found is None or (isinstance(found, Sized) and len(found) == 0)
    return "answered with nothing" if empty else None


async def check(questions: dict[str, Question], pause: float = PAUSE_SECONDS) -> dict[str, str]:
    """The broken sources and what is wrong. Each one gets a second chance."""
    broken = await _ask_all(questions)
    if broken:
        await asyncio.sleep(pause)
        broken = await _ask_all({name: questions[name] for name in broken})
    return broken


async def _ask_all(questions: dict[str, Question]) -> dict[str, str]:
    answers = await asyncio.gather(*(problem_of(ask) for ask in questions.values()))
    return {name: problem for name, problem in zip(questions, answers, strict=True) if problem}


def report(names: list[str], broken: dict[str, str]) -> str:
    """A table in Markdown, which GitHub shows on the page of the run."""
    lines = ["| Source | State |", "| --- | --- |"]
    for name in names:
        # The text comes from a stranger, so it must not break the table.
        state = " ".join(broken[name].split()).replace("|", "/")[:200] if name in broken else ""
        lines.append(f"| {name} | {f'BROKEN: {state}' if state else 'works'} |")
    return "\n".join(lines)


async def main() -> int:
    config = Settings()
    start = date.today() + timedelta(days=60)
    end = start + timedelta(days=5)
    flight = FlightQuery(
        origins=["WAW"], destination="Barcelona", departure_date=start, return_date=end
    )
    stay = StayQuery(destination="Barcelona", check_in=start, check_out=end)
    ride = RideQuery(start="Madrid", end="Barcelona", day=start)
    ferry = RideQuery(start="Athens", end="Mykonos", day=start)
    tour = TourQuery(destination="Barcelona", wish="Sagrada Familia tour", start=start, end=end)
    safari = TourQuery(
        destination="Nairobi", wish="safari", start=start, end=end, min_days=2, max_days=5
    )
    hire = HireQuery(
        pickup="BCN",
        dropoff="BCN",
        start=datetime.combine(start, time(12)),
        end=datetime.combine(end, time(12)),
    )
    timeout = config.provider_timeout_seconds

    def tools(url: str) -> McpToolCaller:
        return McpToolCaller(url, timeout)

    async with (
        httpx.AsyncClient(timeout=timeout) as client,
        tools(config.kiwi_mcp_url) as kiwi,
        tools(config.trivago_mcp_url) as trivago,
        tools(config.skiplagged_mcp_url) as skiplagged,
        tools(config.viator_mcp_url) as viator,
        tools(config.tourradar_mcp_url) as tourradar,
        tools(config.virail_mcp_url) as virail,
        tools(config.ferryhopper_mcp_url) as ferryhopper,
        tools(config.car_rental_brain_mcp_url) as cars,
        tools(config.campsites_mcp_url) as camping,
    ):
        rates = Rates(client)

        async def flights() -> object:
            offers, _ = await KiwiFlights(kiwi).search(flight, WARSAW, BARCELONA)
            return offers

        async def stays() -> object:
            # The search itself asks many times, and one answer is enough to know.
            return await TrivagoStays(trivago)._ask(stay, BARCELONA, None)

        async def campsites() -> object:
            # Without the guide it answers from the map or with a guess, which would hide a failure.
            found = await Campsites(client, rates, camping).search(stay, BARCELONA)
            return [site for site in found if site.provider == GUIDE]

        async def hours() -> object:
            return (await Sights(client).find("Museu Picasso", "Barcelona")).hours

        async def matches() -> object:
            season = date.today().year - (date.today().month < 8)
            return await Fixtures(client).search(
                "es.1", "Barcelona", date(season, 9, 1), date(season + 1, 4, 30)
            )

        questions: dict[str, Question] = {
            "Kiwi (flights)": flights,
            "Skiplagged (flights)": lambda: SkiplaggedFlights(skiplagged).search(
                flight, ["WAW"], ["BCN"]
            ),
            "Trivago (stays)": stays,
            "Virail (trains, buses)": lambda: Virail(virail, rates).search(
                ride, Place("Madrid", "Spain"), BARCELONA
            ),
            "Ferryhopper (ferries)": lambda: Ferries(ferryhopper, rates).search(
                ferry, Place("Athens", "Greece"), Place("Mykonos", "Greece")
            ),
            "Viator (tours)": lambda: ViatorTours(viator).search(tour, "Barcelona"),
            "TourRadar (long tours)": lambda: TourRadarTours(tourradar, rates).search(
                safari, "Nairobi"
            ),
            "Car Rental Brain (cars)": lambda: CarRentalBrain(cars).search(hire),
            "BuscaTuCamping (campsites)": campsites,
            "OpenVan (roads)": lambda: OpenVan(client).drive(WARSAW, BARCELONA, "petrol", 7),
            "OpenVan (tolls)": lambda: OpenVan(client).tolls(WARSAW, BARCELONA),
            "Overpass (beaches)": lambda: Beaches(client).around(BARCELONA),
            "Nominatim (opening hours)": hours,
            "Open-Meteo (places)": lambda: PlaceResolver(client).resolve("Barcelona"),
            "openfootball (matches)": matches,
            "NBP (exchange rates)": lambda: rates.in_pln("EUR"),
            "Wikimedia (photos)": lambda: CommonsPhotos(client).find(
                Subject("Barcelona", "Spain", 41.39, 2.17)
            ),
        }
        broken = await check(questions)
    print(report(list(questions), broken))
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
