"""What the user has to choose before exact offers are searched.

The prompt asks for it too, but the model followed it only sometimes: it made up the nights of a
route, or a drive of 18 hours in one day, and searched at once.
"""

import logging
import re
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.agent.route import LONG_DAY, TOO_LONG_DAY
from app.agent.state import Stop, TripBrief
from app.search.engine import SearchEngine
from app.search.places import plain
from app.search.providers.base import PlaceError, ProviderError
from app.search.schemas import RoadLeg, RoadOffer
from app.search.towns import Halts

# After so many tries without a card the sources are silent or the wish is unusual.
TRIES = 2
NUMBERS = {
    1: "jedn",
    2: "dw",
    3: "trz",
    4: "czter",
    5: "piec|pieci",
    6: "szesc",
    7: "siedem|siedmi|tydzien",
    8: "osiem|osmi",
    9: "dziewiec",
    10: "dziesiec",
}
# "8 maja", "od 8 do 15" and "2 osoby" are not nights.
NOT_NIGHTS = (
    r"(?!\s*(?:[.:]\d|(?:do|-|–)\s*\d|zl|os[oó]b|doros|dziec|lat|stycz|lut|mar[cz]|kwie|maj|czerw|lip|sierp|wrze"
    r"|pazdz|listop|grud))"
)
# About how much of the way fits in one day.
GOOD_DAY = 8 * 60
# In a camper, which is slower than a car, and with children younger than this.
EASY_DAY = 6 * 60
SMALL = 7
# How far a number may stand from the name of the town.
NEAR = 25
# OpenVan allows 30 in a minute, and the prices of the routes need some of them.
QUESTIONS = 12

log = logging.getLogger(__name__)


def choose_first(state: dict[str, Any], brief: TripBrief) -> str | None:
    """Why this route must not be searched yet, or None."""
    if not brief.route or had_a_choice(state) or _said_nights(state, brief.route):
        return None
    return (
        "The route is not settled: the user has not said how many nights they want in each town, "
        "so these are yours. Call propose_routes with two or three routes and let them choose. "
        "When they gave only two ends, one route has just these two and another a stop between."
    )


async def sleep_on_the_way(
    engine: SearchEngine, state: dict[str, Any], brief: TripBrief, road: RoadOffer | None
) -> str | None:
    """Why this drive must not be offered without a night on the way, or None."""
    if road is None or not brief.by_road or brief.route or had_a_choice(state):
        return None
    far = longest_drive(road)
    if far.minutes <= TOO_LONG_DAY:
        return None
    if not (nights := nights_on_the_way(brief, far.minutes)):
        return None  # The card of the straight way warns about the drive.
    # "At least" two nights made the model add stops, and four of ten nights were left there.
    away = _nights_away(brief)
    left = f"the other {away - 2 * nights}" if away else "all the others"
    towns = await towns_between(engine, brief, road, nights, QUESTIONS)
    if len(towns) == 2:
        where = "in every town of its line below"
        checked = "\nThe code has checked these drives:\n" + "\n".join(towns)
    else:
        # Without the distances the model tried five times until the towns were right.
        hours = (round(far.minutes * n / (nights + 1) / 60) for n in range(1, nights + 1))
        about = " and ".join(map(str, hours))
        where = f"in a town about {about} hours of driving from {far.start}"
        checked = "".join(f"\nThe code has checked one: {line}" for line in towns)
    return (
        f"Not searched: {far.start} to {far.end} is {far.minutes // 60}h{far.minutes % 60:02} of "
        f"driving, too much for one day. Call propose_routes with two routes. Each of them: one "
        f"night {where}, the same on the way back in the opposite order, and {left} night(s) in "
        f"{brief.destination}. The two routes go through different towns. When the user named a "
        "town on the way, both have it in place of the nearest one. Write the towns in the order "
        "they pass them. No drive between two of them "
        f"may be over {TOO_LONG_DAY // 60} hours.{checked}"
    )


async def towns_between(
    engine: SearchEngine, brief: TripBrief, road: RoadOffer, nights: int, questions: int
) -> list[str]:
    """Up to two ways to divide the longest drive, for the model: "Kraków, Poland (5h50), then
    Budapest, Hungary (6h10), then 7h05 to Split". It used to guess, and most of its towns did not
    fit. Empty when nobody knows, and then the model still has to choose by itself."""
    leg = longest_drive(road)
    try:
        rows = await engine.halts(road, leg, nights, questions // (nights + 1))
        near = [row for row in rows if max(row.minutes) <= LONG_DAY]
        if rows and not near:
            log.info("Every town from %s to %s is too far: %s", leg.start, leg.end, rows)
        rows = near
        if brief.rejected:
            rows = [row for row in rows if not await _has_rejected(engine, brief, row)]
    except ProviderError as error:
        log.warning("The towns on the way are not known: %r", error)
        return []
    lines = []
    for row in rows[:2]:
        times = [f"{minutes // 60}h{minutes % 60:02}" for minutes in row.minutes]
        towns = [f"{town} ({time})" for town, time in zip(row.towns, times[:-1], strict=True)]
        lines.append(f"{', then '.join(towns)}, then {times[-1]} to {leg.end}")
    return lines


def longest_drive(road: RoadOffer) -> RoadLeg:
    """The first one of them, so on the way there and not on the way back."""
    return max(road.legs, key=lambda leg: leg.minutes)


async def _has_rejected(engine: SearchEngine, brief: TripBrief, row: Halts) -> bool:
    # The note has Polish names.
    towns = (town.rsplit(", ", 1) for town in row.towns)
    try:
        return any([brief.has_rejected(await engine.polish_name(*town)) for town in towns])
    except PlaceError:
        return True  # A route could not use such a town either.


def nights_on_the_way(brief: TripBrief, minutes: int, drives: int = 2) -> int | None:
    """How many each of so long `drives` needs, or None when the trip is too short. Usually there
    are two: there and back."""
    # The way through a town is longer than the straight one, so not every day can be full. A
    # route has up to eight stops, so three there, three back and the destination.
    nights = _full_days(minutes)
    away = _nights_away(brief)
    if brief.transport == "camper" or min(brief.children_ages, default=18) < SMALL:
        # Only when at least half of the nights are left for the destination.
        easy = _full_days(minutes, EASY_DAY)
        if away is None or away >= 2 * drives * easy:
            nights = easy
    return nights if away is None or away > drives * nights else None


def _full_days(minutes: int, day: int = GOOD_DAY) -> int:
    return min(max(minutes // day, 1), 3)


def _nights_away(brief: TripBrief) -> int | None:
    if brief.departure_date and brief.return_date:
        return (brief.return_date - brief.departure_date).days
    return brief.nights


def had_a_choice(state: dict[str, Any]) -> bool:
    messages = state["messages"]
    shown = [m.artifact or {} for m in messages if isinstance(m, ToolMessage)]
    if any("routes" in artifact or "proposal" in artifact for artifact in shown):
        return True
    calls = [call["name"] for m in messages if isinstance(m, AIMessage) for call in m.tool_calls]
    return calls.count("propose_routes") >= TRIES


def _said_nights(state: dict[str, Any], route: list[Stop]) -> bool:
    said = [plain(m.content[-1]["text"]) for m in state["messages"] if isinstance(m, HumanMessage)]
    return all(any(_nights_near(stop, text) for text in said) for stop in route)


def _nights_near(stop: Stop, text: str) -> bool:
    """ "3 noce w Wenecji", "Wenecja trzy noce". Polish changes the end of a name, not its start."""
    name = plain(stop.city.partition(",")[0])
    town = rf"\b{re.escape(name[: 3 if len(name) <= 5 else 4])}\w*"
    words = f"|(?:{NUMBERS[stop.nights]})\\w*\\b" if stop.nights in NUMBERS else ""
    number = rf"\b(?:{stop.nights}\b{words}){NOT_NIGHTS}"
    between = rf".{{0,{NEAR}}}?"
    return bool(re.search(f"{town}{between}{number}|{number}{between}{town}", text))
