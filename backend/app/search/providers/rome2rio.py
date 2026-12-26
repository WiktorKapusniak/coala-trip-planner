"""Which means of transport connect two places, how long they take and who runs them.

Only the answer meant for a language model is read: the kinds of transport, the time and the
carriers. It holds no prices and no hours. The rest is for the widget of Rome2Rio, so it is left
alone, and the user gets a link to their page.
"""

from typing import Any
from urllib.parse import quote

from pydantic import BaseModel

from app.search.cache import TimedCache
from app.search.places import Place
from app.search.providers.base import ToolCaller
from app.search.schemas import RideMode

NAME = "rome2rio"
KEEP_SECONDS = 24 * 3600
# The first word that fits decides: "Train to Oslo Airport, fly" is a flight and "Train, car
# ferry" is a ferry.
MODES: list[tuple[str, RideMode]] = [
    ("fly", "plane"),
    ("ferry", "ferry"),
    ("train", "train"),
    ("bus", "bus"),
    ("coach", "bus"),
    ("drive", "car"),
]


class Way(BaseModel):
    mode: RideMode
    minutes: int
    carriers: list[str] = []


class Rome2Rio:
    name = NAME

    def __init__(self, call: ToolCaller) -> None:
        self._call = call
        self._cache = TimedCache(KEEP_SECONDS)

    async def ways(self, start: Place, end: Place) -> list[Way]:
        """At most one way for each means of transport, the best one."""
        question = {"origin": _name(start), "destination": _name(end), "currencyCode": "PLN"}
        key = question["origin"], question["destination"]
        if saved := self._cache.get(key):
            return saved[1]
        data = await self._call("get-routes", question)
        found: dict[RideMode, Way] = {}
        for item in data.get("available_routes") or []:
            if way := parse(item):
                found.setdefault(way.mode, way)
        ways = list(found.values())
        self._cache.put(key, ways)
        return ways


def parse(item: dict[str, Any]) -> Way | None:
    name = str(item.get("name") or "").casefold()
    mode = next((mode for word, mode in MODES if word in name), None)
    if mode is None or not item.get("duration"):
        return None
    return Way(mode=mode, minutes=item["duration"], carriers=item.get("carriers") or [])


def page(start: Place, end: Place) -> str:
    """Where the user can see the hours and buy a ticket."""
    return f"https://www.rome2rio.com/map/{quote(_name(start))}/{quote(_name(end))}"


def _name(place: Place) -> str:
    return ", ".join(filter(None, [place.name, place.country]))
