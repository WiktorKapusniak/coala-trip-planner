"""What the user has to choose before exact offers are searched.

The prompt asks for it too, but the model followed it only sometimes: it made up the nights of a
route, or a drive of 18 hours in one day, and searched at once.
"""

import re
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.agent.route import LONG_DAY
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
# How far a number may stand from the name of the town.
NEAR = 25


def choose_first(state: dict[str, Any], brief: TripBrief) -> str | None:
    """Why this route must not be searched yet, or None."""
    if not brief.route or _had_a_choice(state) or _said_nights(state, brief.route):
        return None
    return (
        "The route is not settled: the user has not said how many nights they want in each town, "
        "so these are yours. Call propose_routes with two or three routes and let them choose. "
        "When they gave only two ends, one route has just these two and another a stop between."
    )


def sleep_on_the_way(state: dict[str, Any], brief: TripBrief, road: RoadOffer | None) -> str | None:
    """Why this drive must not be offered without a night on the way, or None."""
    if road is None or not brief.by_road or brief.route or _had_a_choice(state):
        return None
    far = max(road.legs, key=lambda leg: leg.minutes)
    if far.minutes <= LONG_DAY:
        return None
    return (
        f"Not searched: {far.start} to {far.end} is {far.minutes // 60}h{far.minutes % 60:02} of "
        "driving, too much for one day. Call propose_routes with a night in a town on the way, "
        "there and back, and as many nights as possible at the destination."
    )


def _had_a_choice(state: dict[str, Any]) -> bool:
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
