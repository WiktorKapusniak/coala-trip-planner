"""Tools for people who do not know yet where to go: rough prices first, then cards."""

from typing import Annotated, Any

from langchain.tools import tool
from langchain_core.messages import AnyMessage, HumanMessage, ToolMessage
from langgraph.types import Command
from pydantic import BaseModel, Field

from app.agent.context import Runtime, answer
from app.agent.explorer import MAX_CITIES, Area, Idea, explore, recheck
from app.agent.period import When
from app.agent.profile import load_profile
from app.agent.school import lessons_lost, may_be_winter_break
from app.agent.state import BriefChanges, TripBrief, brief_of, searched_part
from app.search.places import plain
from app.search.providers.base import ProviderError

# A mark on a place whose price was checked for another note.
OLD = "old"
# What the rough prices hold besides the stay.
WAY = {
    "plane": "flight and a stay rated 8.0 or more",
    "car": "fuel, tolls and a stay rated 8.0 or more",
    "camper": "fuel, tolls, hire of the camper and the average price of a campsite",
    "own": "a stay rated 8.0 or more",
}
# Prices move by a few złoty all the time.
SAME_PRICE = 30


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
    if brief.needs_home and not brief.origins:
        return answer(runtime, "Not checked. Ask which city they can start from.")
    changes = {"destination": None, "adults": brief.adults or 2}
    guessed = []
    if not (brief.departure_date and brief.return_date):
        if not (brief.period or brief.departure_date):
            guessed.append("when")
        if not brief.nights:
            guessed.append(f"how long, and these prices are for {nights} nights")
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
        found, missing = await explore(
            runtime.context.engine, trip, [treat, *areas] if treat else areas, report
        )
    except (ProviderError, ValueError) as error:
        return answer(runtime, f"Not checked: {error}")
    if not found:
        text = "Nothing found there on these dates. Try other places."
        return answer(runtime, "\n".join([text, *_no_price(missing)]))
    ideas = dict(runtime.state.get("ideas") or {})
    seen = places_shown(runtime.state)
    async with runtime.context.sessions() as session:
        known = await load_profile(session, runtime.context.user_key)
    way = f"hired car, {WAY['plane']}" if trip.rents_car else WAY[trip.transport]
    lines = [f"Rough prices for {_people(trip)}, {way}:"]
    for idea in found:
        number = f"D{len(ideas) + 1}"
        ideas[number] = idea.model_dump(mode="json")
        again = " | ALREADY SHOWN" if idea.name in seen else ""
        if before := known.turned_down(idea.name):
            again += f" | TURNED DOWN ON AN EARLIER TRIP: {before.why or 'no reason given'}"
        lines.append(f"{number} | {_line(idea, trip)}{again}")
    if brief.adults is None:
        lines.append("The number of people is assumed. Ask about it.")
    if guessed:
        lines.append(f"The user did not say {' or '.join(guessed)}. Say what you assumed and ask.")
    lines += _no_price(missing)
    if treat and treat.name not in missing:
        lines.append(f"{treat.name} is the treat: show it too, unless it is far over the budget.")
    lines.append("Now call show_destinations.")
    return answer(runtime, "\n".join(lines), ideas=ideas)


@tool
async def recheck_destinations(runtime: Runtime) -> Command:
    """Price the places from the cards again, after the airport, dates or people have changed.
    Takes 10-20 s."""
    brief = brief_of(runtime.state)
    known = dict(runtime.state.get("ideas") or {})
    old = to_recheck(known, places_shown(runtime.state), brief)
    if not old:
        return answer(runtime, "Nothing to price again. Call check_destinations.")
    if brief.needs_home and not brief.origins:
        return answer(runtime, "Not checked. Ask which city they can start from.")
    # A note without dates takes those of the cards.
    changes = {"destination": None, "adults": brief.adults or 2}
    trip = with_destination(brief, old[0]).model_copy(update=changes)

    def report(text: str) -> None:
        runtime.stream_writer({"status": text})

    try:
        trip.model_copy(update={"destination": old[0].name}).check()
        found = await recheck(runtime.context.engine, trip, old, report)
    except (ProviderError, ValueError) as error:
        return answer(runtime, f"Not checked: {error}")
    lines = [f"The same places for {_people(trip)}, with the note as it is now:"]
    for idea in found:
        number = f"D{len(known) + 1}"
        known[number] = idea.model_dump(mode="json")
        lines.append(f"{number} | {_line(idea, trip)} | {_change(idea)}")
    names = {idea.name for idea in found}
    if lost := [idea.name for idea in old if idea.name not in names]:
        lines.append(f"No price now for: {'; '.join(lost)}. Say so.")
    if found:
        lines.append(
            "Now call show_destinations with those that got cheaper or still suit them, and say "
            "which ones changed the most and why."
        )
    return answer(runtime, "\n".join(lines), ideas=known)


def _no_price(missing: dict[str, str]) -> list[str]:
    """Without this the model showed the rest, and the user wondered where one place went."""
    if not missing:
        return []
    places = "; ".join(f"{name}: {why}" for name, why in missing.items())
    return [
        f"No price for {places}. Tell the user, unless it is a wider region of the places above."
    ]


def _change(idea: Idea) -> str:
    difference = idea.total_price - idea.old_price
    if abs(difference) < SAME_PRICE:
        return "price as before"
    return f"{'DEARER' if difference > 0 else 'CHEAPER'} by {abs(difference):.0f} PLN"


def priced_part(brief: TripBrief) -> dict[str, Any]:
    """The prices on the cards of places hold only for these. Nobody named means two adults."""
    limits = {"min_rating", "min_stars", "near", "accept_tiring", "tour", "destination"}
    return searched_part(brief) | {"adults": brief.adults or 2} | dict.fromkeys(limits)


def with_old_prices(state: dict[str, Any]) -> dict[str, Any]:
    """The note has changed, so the numbers of the places found so far cannot be shown again."""
    return {n: idea | {OLD: True} for n, idea in (state.get("ideas") or {}).items()}


def to_recheck(ideas: dict[str, Any], shown: list[str], brief: TripBrief) -> list[Idea]:
    """The places on the cards that have only an old price, the last ones first."""
    latest = {idea["name"]: idea for idea in ideas.values()}
    old = [latest[name] for name in reversed(shown) if latest.get(name, {}).get(OLD)]
    # Conversations from before this change do not know the city.
    known = [Idea.model_validate(i) for i in old if i.get("city")]
    return [i for i in known if not brief.has_rejected(i.name)][:MAX_CITIES]


@tool
async def show_destinations(
    picks: Annotated[list[Pick], Field(min_length=1, max_length=6)], runtime: Runtime
) -> Command:
    """Show the user up to six checked destinations with their rough prices."""
    ideas = runtime.state.get("ideas") or {}
    if unknown := [p.number for p in picks if p.number not in ideas]:
        return answer(runtime, f"Not shown. There is no {', '.join(unknown)}.")
    if old := [p.number for p in picks if ideas[p.number].get(OLD)]:
        text = f"Not shown. {', '.join(old)} have prices for the old note. "
        return answer(runtime, text + "Call recheck_destinations or check_destinations.")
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


def just_shown(state: dict[str, Any]) -> bool:
    """Whether the cards came after the last words of the user, who has not answered them yet."""
    for message in reversed(state["messages"]):
        if isinstance(message, HumanMessage):
            return False
        if _has_cards(message):
            return True
    return False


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


IDEA_TOOLS = [check_destinations, recheck_destinations, show_destinations]


def _people(trip: TripBrief) -> str:
    children = f" and {len(trip.children_ages)} children" if trip.children_ages else ""
    return f"{trip.adults} adults{children}"


def _line(idea: Idea, trip: TripBrief) -> str:
    parts = [idea.name, f"{idea.departure} to {idea.back}"]
    if idea.flight_price is not None:
        stops = "direct" if idea.stops == 0 else f"{idea.stops} stops"
        parts.append(f"flight {idea.flight_price:.0f} PLN from {idea.from_airport}, {stops}")
    if idea.road_price is not None:
        hours = f"{idea.road_minutes // 60}h{idea.road_minutes % 60:02}"
        parts.append(
            f"by car {idea.road_km} km and {hours} one way, fuel and tolls there and back "
            f"{idea.road_price:.0f} PLN"
        )
    if idea.hire_price is not None:
        parts.append(f"hire of the {'camper' if idea.camper else 'car'} {idea.hire_price:.0f} PLN")
    elif trip.rents_car:
        parts.append("price of a hired car NOT KNOWN, so not in the sum")
    parts += [f"stay {idea.stay_price:.0f} PLN", f"together {idea.total_price:.0f} PLN"]
    if (budget := trip.total_budget()) and idea.total_price > budget:
        parts.append("OVER budget")
    if lost := lessons_lost(idea.departure, idea.back, trip.children_ages):
        winter = may_be_winter_break(idea.departure, idea.back)
        parts.append(
            f"SCHOOL TIME, about {lost} days of lessons lost"
            + (" unless it is the winter break of their region" if winter else "")
        )
    if idea.cautions:
        parts.append(f"the card warns: {'; '.join(idea.cautions)}")
    return " | ".join(parts)
