"""League fixtures from openfootball: free public files, one for a league and a season."""

import re
import time
import unicodedata
from datetime import date
from typing import Any, Literal

import httpx
from pydantic import BaseModel

from app.search.providers.base import ProviderError

URL = "https://raw.githubusercontent.com/openfootball/football.json/master"
KEEP_SECONDS = 12 * 3600
League = Literal["en.1", "en.2", "es.1", "de.1", "it.1", "fr.1", "nl.1", "pt.1"]
# Parts of club names that say nothing about which club it is.
COMMON = {"fc", "cf", "ac", "as", "sc", "ca", "cd", "ud", "sv", "rcd", "de", "the", "club", "1"}


class Match(BaseModel):
    day: date
    hour: str | None  # local time; None until the league confirms it
    home: str
    away: str


class UnknownTeam(ProviderError):
    """The league has no such team. The message lists the ones it has."""


class Fixtures:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client
        self._seasons: dict[str, tuple[float, list[dict[str, Any]]]] = {}

    async def search(self, league: League, team: str, start: date, end: date) -> list[Match]:
        seasons = dict.fromkeys(_season(day) for day in (start, end))
        rows = [row for season in seasons for row in await self._season(f"{season}/{league}")]
        if not rows:
            raise ProviderError("the schedule for this season is not published yet")
        name = _pick(team, sorted({row["team1"] for row in rows}))
        return [
            Match(day=row["date"], hour=row.get("time"), home=row["team1"], away=row["team2"])
            for row in sorted(rows, key=lambda r: r["date"])
            if name in (row["team1"], row["team2"])
            and start.isoformat() <= row["date"] <= end.isoformat()
        ]

    async def _season(self, path: str) -> list[dict[str, Any]]:
        saved_at, rows = self._seasons.get(path, (0.0, []))
        if saved_at and time.monotonic() - saved_at < KEEP_SECONDS:
            return rows
        try:
            response = await self._client.get(f"{URL}/{path}.json")
            if response.status_code != 404:
                response.raise_for_status()
                rows = response.json()["matches"]
        except (httpx.HTTPError, ValueError, KeyError) as error:
            raise ProviderError("the fixtures source does not answer") from error
        self._seasons[path] = (time.monotonic(), rows)
        return rows


def _season(day: date) -> str:
    """European leagues play from August to May: 2027-05-02 belongs to 2026-27."""
    first = day.year if day.month >= 7 else day.year - 1
    return f"{first}-{(first + 1) % 100:02}"


def _pick(wanted: str, teams: list[str]) -> str:
    words = _words(wanted)
    exact = [t for t in teams if _words(t) == words]
    close = exact or [t for t in teams if words and words <= _words(t)]
    if len(close) != 1:
        raise UnknownTeam(f"no single team '{wanted}' here. Teams: {', '.join(close or teams)}")
    return close[0]


def _words(name: str) -> set[str]:
    plain = unicodedata.normalize("NFKD", name.casefold()).encode("ascii", "ignore").decode()
    return set(re.findall(r"\w+", plain)) - COMMON
