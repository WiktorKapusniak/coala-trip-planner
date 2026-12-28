"""What the user has to choose before exact offers are searched.

The prompt asks for it too, but the model followed it only sometimes: it made up the nights of a
route, or a drive of 18 hours in one day, and searched at once.
"""

import re
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.agent.route import TOO_LONG_DAY
from app.agent.state import Stop, TripBrief
from app.search.places import plain
from app.search.schemas import RoadOffer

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


def choose_first(state: dict[str, Any], brief: TripBrief) -> str | None:
    """Why this route must not be searched yet, or None."""
    if not brief.route or had_a_choice(state) or _said_nights(state, brief.route):
        return None
    return (
        "The route is not settled: the user has not said how many nights they want in each town, "
        "so these are yours. Call propose_routes with two or three routes and let them choose. "
        "When they gave only two ends, one route has just these two and another a stop between."
    )


def sleep_on_the_way(state: dict[str, Any], brief: TripBrief, road: RoadOffer | None) -> str | None:
    """Why this drive must not be offered without a night on the way, or None."""
    if road is None or not brief.by_road or brief.route or had_a_choice(state):
        return None
    far = max(road.legs, key=lambda leg: leg.minutes)
    if far.minutes <= TOO_LONG_DAY:
        return None
    if not (nights := nights_on_the_way(brief, far.minutes)):
        return None  # The card of the straight way warns about the drive.
    # "At least" two nights made the model add stops, and four of ten nights were left there.
    away = _nights_away(brief)
    left = f"the other {away - 2 * nights}" if away else "all the others"
    # Without the distances the model tried five times until the towns were right.
    hours = (round(far.minutes * n / (nights + 1) / 60) for n in range(1, nights + 1))
    where = " and ".join(map(str, hours))
    return (
        f"Not searched: {far.start} to {far.end} is {far.minutes // 60}h{far.minutes % 60:02} of "
        "driving, too much for one day. Call propose_routes with two routes. Each of them: one "
        f"night in a town about {where} hours of driving from {road.legs[0].start}, the same on "
        f"the way back, and {left} night(s) in {brief.destination}. The two routes go through "
        "different towns, but both keep every town the user named. Write the towns in the order "
        f"they pass them. No drive between two of them may be over {TOO_LONG_DAY // 60} hours."
    )


def nights_on_the_way(brief: TripBrief, minutes: int) -> int | None:
    """How many such a drive needs in each direction, or None when the trip is too short."""
    # The way through a town is longer than the straight one, so not every day can be full. A
    # route has up to eight stops, so three there, three back and the destination.
    nights = min(max(minutes // GOOD_DAY, 1), 3)
    away = _nights_away(brief)
    if brief.transport == "camper" or min(brief.children_ages, default=18) < SMALL:
        # Only when at least half of the nights are left for the destination.
        easy = min(max(minutes // EASY_DAY, 1), 3)
        if away is None or away >= 4 * easy:
            nights = easy
    return nights if away is None or away > 2 * nights else None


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
