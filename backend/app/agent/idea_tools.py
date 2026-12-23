"""Tools for people who do not know yet where to go: rough prices first, then cards."""

from typing import Annotated, Any

from langchain.tools import tool
from langchain_core.messages import AnyMessage, ToolMessage
from langgraph.types import Command
from pydantic import BaseModel, Field

from app.agent.context import Runtime, answer
from app.agent.explorer import Area, Idea, explore
from app.agent.period import When
from app.agent.state import BriefChanges, TripBrief, brief_of
from app.search.places import plain
from app.search.providers.base import ProviderError


class Pick(BaseModel):
    number: str = Field(description="Number from check_destinations, such as D2")
    why: str = Field(
        max_length=160,
        description="One sentence for the user: why it suits them. Nothing about the price",
    )


@tool
async def check_destinations(
    areas: Annotated[list[Area], Field(min_length=1, max_length=6)],
    treat: Area | None,
    runtime: Runtime,
    when: When | None = None,
    nights: Annotated[int, Field(ge=1, le=60)] | None = None,
) -> Command:
    """Get rough prices of possible destinations, before the user has chosen one. Takes 10-20 s.

    Args:
        areas: Five different places that suit the user.
        treat: One more that uses more of the budget and still suits the user: another continent \
within a reasonable flight, or a dearer island or country. null only if they named the place or \
asked for cheap.
        when: Only if the note has no time at all: a likely one, such as the next three months.
        nights: Only if the note does not say how long: a likely number, such as 7.
    """
    brief = brief_of(runtime.state)
    if brief.transport == "plane" and not brief.origins:
        return answer(runtime, "Not checked. Ask which city they can start from.")
    changes = {"destination": None, "adults": brief.adults or 2}
    if not (brief.departure_date and brief.return_date):
        # What the user said comes first, and a guess only fills the gaps.
        guess = BriefChanges(
            when=None if brief.period or brief.departure_date else when,
            nights=None if brief.nights else nights,
        )
        try:
            brief = brief.updated(guess)
        except ValueError as error:
            return answer(runtime, f"Not checked: {error}")
        if not (brief.departure_date and brief.return_date):
            return answer(runtime, "Not checked. Give what the note has not got: when or nights.")
    trip = brief.model_copy(update=changes)

    def report(text: str) -> None:
        runtime.stream_writer({"status": text})

    try:
        # The destination is only a placeholder here: the check needs a complete note.
        trip.model_copy(update={"destination": areas[0].name}).check()
        found = await explore(
            runtime.context.engine, trip, [treat, *areas] if treat else areas, report
        )
    except (ProviderError, ValueError) as error:
        return answer(runtime, f"Not checked: {error}")
    if not found:
        return answer(runtime, "Nothing found there on these dates. Try other places.")
    ideas = dict(runtime.state.get("ideas") or {})
    seen = places_shown(runtime.state)
    lines = [f"Rough prices for {_people(trip)}, flight and a stay rated 8.0 or more:"]
    for idea in found:
        number = f"D{len(ideas) + 1}"
        ideas[number] = idea.model_dump(mode="json")
        again = " | ALREADY SHOWN" if idea.name in seen else ""
        lines.append(f"{number} | {_line(idea, trip)}{again}")
    if brief.adults is None:
        lines.append("The number of people is assumed. Ask about it.")
    if treat:
        lines.append(f"{treat.name} is the treat: show it too, unless it is far over the budget.")
    lines.append("Now call show_destinations.")
    return answer(runtime, "\n".join(lines), ideas=ideas)


@tool
async def show_destinations(
    picks: Annotated[list[Pick], Field(min_length=1, max_length=6)], runtime: Runtime
) -> Command:
    """Show the user up to six checked destinations with their rough prices."""
    ideas = runtime.state.get("ideas") or {}
    if unknown := [p.number for p in picks if p.number not in ideas]:
        return answer(runtime, f"Not shown. There is no {', '.join(unknown)}.")
    brief = brief_of(runtime.state)
    if gone := [p.number for p in picks if brief.has_rejected(ideas[p.number]["name"])]:
        return answer(runtime, f"Not shown. The user has already rejected {', '.join(gone)}.")
    budget = brief.total_budget()
    cards = []
    for pick in picks:
        idea = Idea.model_validate(ideas[pick.number])
        over = budget is not None and idea.total_price > budget
        cards.append(idea.model_dump(mode="json") | {"why": pick.why, "over_budget": over})
    shown = {"people": (brief.adults or 2) + len(brief.children_ages), "cards": cards}
    return answer(runtime, "The destinations are on the screen.", artifact={"ideas": shown})


def places_shown(state: dict[str, Any]) -> list[str]:
    """Names on all the cards so far. The model forgets them and calls the same places new."""
    shown = [m.artifact["ideas"] for m in state["messages"] if _has_cards(m)]
    return list(dict.fromkeys(card["name"] for ideas in shown for card in ideas["cards"]))


def _has_cards(message: AnyMessage) -> bool:
    return isinstance(message, ToolMessage) and "ideas" in (message.artifact or {})


def latest_idea(state: dict[str, Any], name: str) -> Idea | None:
    """The card of a place, also when the user wrote only the city: "Katania"."""
    ideas = [Idea.model_validate(i) for i in (state.get("ideas") or {}).values()]
    return next((i for i in reversed(ideas) if plain(name) in _names(i)), None)


def with_destination(brief: TripBrief, idea: Idea) -> TripBrief:
    changes = BriefChanges(destination=idea.name)
    if not (brief.departure_date and brief.return_date):
        if brief.period:
            changes.nights = (idea.back - idea.departure).days
        else:
            # The card showed these dates, so choosing it means agreeing to them.
            changes.departure_date, changes.return_date = idea.departure, idea.back
    return brief.updated(changes)


def _names(idea: Idea) -> set[str]:
    return {plain(idea.name), plain(idea.name.split(",")[0])}


IDEA_TOOLS = [check_destinations, show_destinations]


def _people(trip: TripBrief) -> str:
    children = f" and {len(trip.children_ages)} children" if trip.children_ages else ""
    return f"{trip.adults} adults{children}"


def _line(idea: Idea, trip: TripBrief) -> str:
    parts = [idea.name, f"{idea.departure} to {idea.back}"]
    if idea.flight_price is not None:
        stops = "direct" if idea.stops == 0 else f"{idea.stops} stops"
        parts.append(f"flight {idea.flight_price:.0f} PLN from {idea.from_airport}, {stops}")
    parts += [f"stay {idea.stay_price:.0f} PLN", f"together {idea.total_price:.0f} PLN"]
    if (budget := trip.total_budget()) and idea.total_price > budget:
        parts.append("OVER budget")
    return " | ".join(parts)
