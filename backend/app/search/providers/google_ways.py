"""How long the way between two towns takes by train, bus or car, from Google Maps through SerpApi.

It uses the same free questions as the flights, 250 a month. A timetable changes twice a year, so
every answer is saved in the database and one pair of towns costs one question.
"""

import asyncio
import re
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlencode

import httpx
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import KnownWays
from app.search.airports import distance_km
from app.search.places import Place
from app.search.providers.base import ProviderError
from app.search.providers.serpapi import URL
from app.search.schemas import RideMode

ACCOUNT = "https://serpapi.com/account.json"
KEEP = timedelta(days=120)
# Nothing found may be a gap in their data, so it is worth asking about again sooner.
KEEP_NOTHING = timedelta(days=30)
# Questions left for the flights.
RESERVE = 50
# In a straight line. Further than this nobody goes by land in a day.
FAR = 1400
# Google sometimes counts on running from one train to another.
SHORT_CHANGE = 8
# A change is worth about this much of a longer ride.
CHANGE_COST = 30
DAY = 24 * 60

Kind = Literal["public", "car"]


class Way(BaseModel):
    mode: RideMode
    minutes: int
    carriers: list[str] = []
    changes: int | None = None
    # The page of the only carrier, where the ticket is sold.
    url: str | None = None


class GoogleWays:
    def __init__(
        self, client: httpx.AsyncClient, api_key: str, sessions: async_sessionmaker[AsyncSession]
    ) -> None:
        self._client, self._api_key, self._sessions = client, api_key, sessions
        # The same two towns are often in a few routes that are priced at the same moment.
        self._running: dict[str, asyncio.Task[list[Way]]] = {}

    async def ways(self, start: Place, end: Place, kind: Kind = "public") -> list[Way]:
        """At most one way for each means of transport, the best one."""
        points = [(p.latitude, p.longitude) for p in (start, end)]
        if any(None in point for point in points) or distance_km(*points) > FAR:
            return []
        # The way back takes as long, so both directions share one answer.
        key = f"{kind} " + " ".join(f"{lat:.2f},{lon:.2f}" for lat, lon in sorted(points))
        if key not in self._running:
            task = self._running[key] = asyncio.create_task(self._find(key, points, kind))
            task.add_done_callback(lambda _: self._running.pop(key, None))
        # A search that gives up must not waste a question that is already paid for.
        return await asyncio.shield(self._running[key])

    async def _find(self, key: str, points: Sequence[tuple], kind: Kind) -> list[Way]:
        async with self._sessions() as session:
            saved = await session.scalar(select(KnownWays).where(KnownWays.key == key))
        if saved:
            keep = KEEP if saved.ways else KEEP_NOTHING
            if datetime.now(UTC) - saved.checked_at < keep:
                return [Way.model_validate(way) for way in saved.ways]
        directions = await self._ask(points, kind)
        try:
            ways = best_ways(directions, kind)
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise ProviderError("Mapy Google odpowiadają w nieznany sposób") from error
        values = {"ways": [way.model_dump() for way in ways], "checked_at": datetime.now(UTC)}
        async with self._sessions() as session:
            row = insert(KnownWays).values(key=key, **values)
            await session.execute(row.on_conflict_do_update(index_elements=["key"], set_=values))
            await session.commit()
        return ways

    async def _ask(self, points: Sequence[tuple], kind: Kind) -> list[dict[str, Any]]:
        account = await self._get(ACCOUNT, {})
        if account.get("total_searches_left", 0) <= RESERVE:
            raise ProviderError("Kończy się miesięczny limit SerpApi, zostawiam go na loty")
        start, end = (f"{lat},{lon}" for lat, lon in points)
        question = {
            "engine": "google_maps_directions",
            "start_coords": start,
            "end_coords": end,
            "hl": "en",
            "gl": "pl",
            "travel_mode": 0 if kind == "car" else 3,
            "time": f"depart_at:{int(usual_morning(datetime.now(UTC)).timestamp())}",
        }
        if kind == "public":
            question["prefer"] = "train"
        data = await self._get(URL, question)
        if "directions" not in data and "any results" not in data.get("error", "any results"):
            raise ProviderError("Mapy Google nie odpowiadają")
        return data.get("directions") or []

    async def _get(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        # The key travels in the address, so errors must never quote the request.
        try:
            response = await self._client.get(url, params=params | {"api_key": self._api_key})
        except httpx.HTTPError:
            raise ProviderError("SerpApi nie odpowiada") from None
        if response.status_code != 200:
            raise ProviderError(f"SerpApi zwraca błąd {response.status_code}")
        return response.json()


def usual_morning(now: datetime) -> datetime:
    """A Tuesday a week or two from now. Timetables for a trip in half a year are not there yet, and
    only the length of the ride is needed."""
    day = now + timedelta(days=7 + (1 - now.weekday()) % 7)
    return day.replace(hour=7, minute=0, second=0, microsecond=0)


def best_ways(directions: list[dict[str, Any]], kind: Kind) -> list[Way]:
    if kind == "car":
        times = [d["duration"] for d in directions if d.get("travel_mode") == "Driving"]
        return [Way(mode="car", minutes=_round(min(times)))] if times else []
    found: dict[RideMode, Way] = {}
    ways = [way for item in directions if (way := parse(item))]
    for way in sorted(ways, key=lambda w: w.minutes + CHANGE_COST * (w.changes or 0)):
        found.setdefault(way.mode, way)
    return list(found.values())


def parse(item: dict[str, Any]) -> Way | None:
    """None for a way with a change that is too short."""
    rides = [t for t in item.get("trips") or [] if t.get("travel_mode") == "Transit"]
    if not rides or any(_wait(a, b) < SHORT_CHANGE for a, b in zip(rides, rides[1:], strict=False)):
        return None
    carriers = {
        c["name"]: c.get("link") for r in rides if (c := r.get("service_run_by")) and c.get("name")
    }
    links = list(carriers.values())
    return Way(
        mode=_mode(max(rides, key=lambda r: r["duration"])),
        minutes=_round(item["duration"]),
        carriers=list(carriers),
        changes=len(rides) - 1,
        url=links[0] if len(links) == 1 and "goo.gl" not in (links[0] or "") else None,
    )


def _mode(ride: dict[str, Any]) -> RideMode:
    """No field says it, so the names of the picture and the carrier decide. The question asks for
    trains."""
    carrier = (ride.get("service_run_by") or {}).get("name")
    text = f"{ride.get('icon')} {ride.get('title')} {carrier}".lower()
    if re.search(r"bus|coach|autocar", text):
        return "bus"
    return "ferry" if re.search(r"ferry|ferries|boat|ship\b", text) else "train"


def _wait(before: dict[str, Any], after: dict[str, Any]) -> int:
    return (_minute(after["start_stop"]["time"]) - _minute(before["end_stop"]["time"])) % DAY


def _minute(text: str) -> int:
    """ "2:25 PM" as minutes from midnight. A narrow space stands before PM."""
    clock = datetime.strptime(" ".join(text.split()), "%I:%M %p")
    return clock.hour * 60 + clock.minute


def _round(seconds: int) -> int:
    return round(seconds / 300) * 5


def page(start: Place, end: Place, car: bool = False) -> str:
    """The same question on Google Maps, for the user."""
    ends = {
        k: ", ".join(filter(None, [p.name, p.country]))
        for k, p in (("origin", start), ("destination", end))
    }
    mode = {"travelmode": "driving" if car else "transit"}
    return f"https://www.google.com/maps/dir/?{urlencode({'api': 1} | ends | mode)}"
