"""The tool that looks for a cheaper version of a trip, and what its buttons do to the note."""

from typing import Any

from langchain.tools import tool
from langgraph.types import Command

from app.agent.context import Runtime, answer
from app.agent.finder import Pair, offer_ids
from app.agent.route_tools import saved_route, with_route
from app.agent.savings import Kind, Saving, Savings, find_savings, with_saving
from app.agent.state import TripBrief, brief_of, places_of, searched_part
from app.search.providers.base import ProviderError
from app.search.repository import load_offers

NAMES: dict[Kind, str] = {
    "when": "another time",
    "airport": "another airport",
    "shorter": "a shorter trip",
}


@tool("find_savings")
async def find_cheaper(
    runtime: Runtime, route: str | None = None, skip: str | None = None
) -> Command:
    """Check what lowers the cost of a trip that is over the budget, or that the user finds too
    dear: another month, another airport, a shorter trip. Shows the changes as cards with what each
    of them saves. Takes 10-30 s.

    Args:
        route: Only for a route from propose_routes that is not in the note yet: its number, such \
as R1. Take the one you would recommend.
        skip: Only for a route with three stops or more: the stop, as named on the card, that the \
user would miss the least. Never one they asked for.
    """
    state = runtime.state
    brief = brief_of(state)
    if brief.tour:
        text = "Not checked: the trip has a tour of a few days. Offer a cheaper or shorter tour."
        return answer(runtime, text)
    try:
        trip = await _on_exact_days(runtime, brief, route)
    except ValueError as error:
        return answer(runtime, f"Not checked: {error}")

    def report(text: str) -> None:
        runtime.stream_writer({"status": text})

    try:
        found = await find_savings(runtime.context.engine, trip, report, skip)
    except (ProviderError, ValueError) as error:
        return answer(
            runtime,
            f"Not checked: {error}. The sources of prices do not answer well now, so do NOT say "
            "that nothing cheaper exists. Name one change yourself and offer to try again later.",
        )
    before = state.get("savings") or {}
    count = len(before.get("cards") or {})
    for number, card in enumerate(found.cards, count + 1):
        card.number = f"C{number}"
    cards = {card.number: card.model_dump(mode="json") for card in found.cards}
    tried = [places_of(trip), *(places_of(with_saving(trip, card)) for card in found.cards)]
    saved = {
        "note": searched_part(brief),
        "current": list(cards),
        "cards": (before.get("cards") or {}) | cards,
        "tried": [*(before.get("tried") or []), *tried],
    }
    screen = {"savings": found.model_dump(mode="json")} if found.cards else None
    return answer(runtime, _describe(found), artifact=screen, savings=saved)


async def _on_exact_days(runtime: Runtime, brief: TripBrief, route: str | None) -> TripBrief:
    """The trip on the days of its cards, because the note may only say which month."""
    if route:
        if not (card := saved_route(runtime.state, route)):
            raise ValueError(f"there is no route {route}")
        brief = with_route(brief, card)
        days = card.departure, card.back
    else:
        if missing := brief.missing():
            shown = ", ".join(runtime.state.get("routes") or {})
            hint = f". For a route from the screen give route: one of {shown}" if shown else ""
            raise ValueError(f"the note has no {', '.join(missing)}{hint}")
        days = brief.departure_date, brief.return_date
        if shown := (runtime.state.get("found") or {}).get("shown"):
            async with runtime.context.sessions() as session:
                offers = await load_offers(session, offer_ids(shown))
            pairs = [Pair.of(variant, offers) for variant in shown]
            days = min(pairs, key=lambda pair: pair.likely_total).note_dates
        elif brief.flex_days:
            raise ValueError(
                "show the cards with propose_trip first"
                if (runtime.state.get("found") or {}).get("offers")
                else "call search_offers first, it finds the best days"
            )
    exact = {"departure_date": days[0], "return_date": days[1], "flex_days": 0}
    return brief.model_copy(update=exact | {"adults": brief.adults or 2})


def _describe(found: Savings) -> str:
    names = [NAMES[kind] for kind in found.useless]
    lines = [f"Checked and not worth it: {', '.join(names)}."] if names else []
    if found.unknown:
        names = [NAMES[kind] for kind in found.unknown]
        lines.append(f"The sources did not answer about: {', '.join(names)}. Say so.")
    if not found.cards:
        return "\n".join(
            [
                "Nothing on the screen: no change saves enough to be worth it.",
                *lines,
                "Say so, and ask if they want to raise the budget or see a cheaper region.",
            ]
        )
    lines = [
        f"Now, {found.departure} to {found.back}: about {found.total_price:.0f} PLN, counted like "
        "the changes below: the cheapest good flight and stays rated 8.0 or more.",
        *(_line(card, any(c.lessons_lost for c in found.cards)) for card in found.cards),
        *lines,
        "The changes are on the screen, each with a button that writes it in the note. Do not "
        "repeat the amounts. Say in two or three sentences which change you would take and what "
        "they lose with it: the weather and the crowds at that time of the year, the way to the "
        "other airport, the place left out. Ask which one they choose. When they choose in words, "
        "write exactly that change with update_trip_brief, new dates with their words in agreed, "
        "and call search_offers.",
    ]
    if found.budget and all(card.over_budget for card in found.cards):
        lines.append(
            "Even so every version is over the budget. Say it first, and ask if they can add the "
            "rest or prefer a cheaper region."
        )
    return "\n".join(lines)


def _line(card: Saving, school_matters: bool) -> str:
    parts = [f"{card.number} {' + '.join(NAMES[kind] for kind in card.kinds)}"]
    parts.append(f"{card.departure} to {card.back}")
    if card.city:
        parts.append(
            f"from {card.city} ({card.airport}), {card.km} km from home, the way there is NOT "
            "in the price"
        )
    if card.left_out:
        parts.append(f"without {card.left_out}")
    parts.append(f"SAVES about {card.saved:.0f} PLN, together {card.total_price:.0f} PLN")
    if card.guessed_ride:
        parts.append(f"nobody gives the price of {card.guessed_ride}, so the sum has an estimate")
    if card.lessons_lost:
        parts.append(
            f"SCHOOL TIME, about {card.lessons_lost} days of lessons lost"
            + (" unless it is the winter break of their region" if card.winter_break else "")
            + ": say it"
        )
    elif school_matters and "when" in card.kinds:
        parts.append(
            "NO LESSONS LOST: for a family with schoolchildren recommend this one first, also "
            "when it saves less"
        )
    if card.over_budget:
        parts.append(f"still {card.over_budget:.0f} PLN over the budget")
    return " | ".join(parts)


def better_time(state: dict[str, Any]) -> str | None:
    """The first card with another time, when it was priced for the note as it is now."""
    cards = (pressed_saving(state, n) for n in (state.get("savings") or {}).get("current", []))
    times = [card for card in cards if card and "when" in card.kinds]
    return _line(times[0], any(card.lessons_lost for card in times)) if times else None


def pressed_saving(state: dict[str, Any], number: str) -> Saving | None:
    """The change from a card, or None when the note is not the one it was priced for."""
    saved = state.get("savings") or {}
    if number not in saved.get("current", []) or saved["note"] != searched_part(brief_of(state)):
        return None
    return Saving.model_validate(saved["cards"][number])


SAVINGS_TOOLS = [find_cheaper]
