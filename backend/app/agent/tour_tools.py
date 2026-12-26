"""Tools for tours and activities at the destination: find, show, add to the trip and remove."""

import re
import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Any

from langchain.tools import tool
from langgraph.types import Command
from pydantic import BaseModel, Field, ValidationError

from app.agent.context import Runtime, answer
from app.agent.plan_tools import chosen_cost, was_said
from app.agent.route import ride_days
from app.agent.state import LongTour, TripBrief, brief_of
from app.agent.tour_card import TourCard, cost_of, outings_of
from app.search.places import plain
from app.search.providers.base import ProviderError
from app.search.repository import save_search
from app.search.schemas import TourOffer, TourQuery

# Costs that can be higher than the tour itself, so the user has to hear about them.
FEES = re.compile(r"\b(fees?|entrance|entry|admission|tickets?|permits?|visas?)\b", re.IGNORECASE)
AMOUNT = re.compile(
    r"(?:zł|pln|eur|euro|usd|gbp|dol\w*|[€$£])\s*(\d[\d ,.]*)"
    r"|(\d[\d ,.]*)\s*(?:zł|pln|eur|euro|usd|gbp|dol|[€$£])",
    re.IGNORECASE,
)
MAX_NOTES = 6

Number = Annotated[str, Field(pattern=r"^T\d+$", description="Tour number, such as T2")]


class TourPick(BaseModel):
    number: Number
    name: str = Field(max_length=70, description="Short name of the tour in the user's language")
    why: str = Field(
        max_length=160,
        description="One sentence for the user: why it suits them. Nothing about the price",
    )
    extra: str | None = Field(
        None,
        max_length=200,
        description="In the user's language: what they still pay for or arrange themselves, from "
        "'not included'. Park fees and entrance tickets always. Skip tips",
    )


@tool
async def search_tours(
    wish: Annotated[str, Field(min_length=3, max_length=80)],
    runtime: Runtime,
    min_days: Annotated[int, Field(ge=1, le=21)] = 1,
    max_days: Annotated[int, Field(ge=1, le=21)] = 1,
    start: date | None = None,
    end: date | None = None,
    city: str | None = None,
) -> Command:
    """Find guided tours, tickets and activities at the destination from the trip note.

    Args:
        wish: What to look for, in English, in a few words like a title of a tour: \
"Colosseum guided tour", "Montserrat day trip", "tapas cooking class", "Masai Mara safari". \
One idea at a time, without dates.
        min_days: 2 or more only for a tour with nights on the way.
        max_days: The longest that suits them. Leave 1 for anything that ends the same day.
        start: Only to look at other days than the trip note has.
        end: Only to look at other days than the trip note has.
        city: Only on a route: the stop to look in, written as in the note.
    """
    brief = brief_of(runtime.state)
    if brief.route:
        stop = next((s.city for s in brief.route if city and _same_town(city, s.city)), None)
        if stop is None:
            stops = ", ".join(s.city for s in brief.route)
            return answer(runtime, f"Not searched. Give city, one of: {stops}.")
        if min_days > 1:
            return answer(runtime, "Not searched. A tour with nights on the way fits no route.")
        brief = brief.model_copy(update={"destination": stop})
        if brief.departure_date and not start:
            start, end = _days_in(brief, stop)
    start, end = start or brief.departure_date, end or brief.return_date or start
    known = {"destination": brief.destination, "adults": brief.adults, "dates": start}
    if missing := [name for name, value in known.items() if not value]:
        return answer(runtime, f"Not searched. Ask about: {', '.join(missing)}.")
    longest = (end - start).days - 1
    if min_days > 1 and min_days > longest:
        return answer(
            runtime,
            f"Not searched. The trip has room for a tour of {max(longest, 0)} days at most, "
            "because they need a night at the destination before it and after it.",
        )
    runtime.stream_writer({"status": "Szukam wycieczek na miejscu"})
    try:
        query = TourQuery(
            destination=brief.destination,
            wish=wish,
            start=start,
            end=end,
            adults=brief.adults,
            children_ages=brief.children_ages,
            min_days=min_days,
            max_days=max_days if min_days == 1 else min(max_days, longest),
        )
        found = await runtime.context.engine.tours(query)
    except (ProviderError, ValidationError) as error:
        return answer(runtime, f"Tours are unavailable: {error}. The rest of the trip still works.")
    if not found.offers:
        return answer(runtime, "Nothing found. Try other words or a more general wish.")
    # The same answer may come from memory, and an offer is saved once for each search.
    offers = [offer.model_copy(update={"id": uuid.uuid4()}) for offer in found.offers]
    async with runtime.context.sessions() as session:
        await save_search(session, "tours", query, offers, found.warnings)
    tours = dict(runtime.state.get("tours") or {})
    lines = [f"Prices are 'from', in PLN, for {query.people} people together and for one person:"]
    for offer in offers:
        number = next((n for n, t in tours.items() if t["url"] == offer.url), f"T{len(tours) + 1}")
        if number not in tours:
            tours[number] = TourCard.of(offer, number).model_dump(mode="json")
        lines.append(f"{number} | {_line(offer)}")
    lines += [f"Warning: {w}" for w in found.warnings]
    lines.append("Now call show_tours with the best ones, or search again with other words.")
    return answer(runtime, "\n".join(lines), tours=tours)


@tool
async def show_tours(
    picks: Annotated[list[TourPick], Field(min_length=1, max_length=4)], runtime: Runtime
) -> Command:
    """Show the user up to four tours as cards with prices, links and a button to add them.

    The one you recommend goes first.
    """
    tours = dict(runtime.state.get("tours") or {})
    if unknown := [p.number for p in picks if p.number not in tours]:
        return answer(runtime, f"Not shown. There is no {', '.join(unknown)}.")
    cards = []
    for pick in picks:
        card = TourCard.model_validate(tours[pick.number])
        try:
            _check_words(pick, card)
        except ValueError as error:
            return answer(runtime, f"Not shown. {pick.number}: {error}")
        words = {"name": pick.name, "why": pick.why, "extra": pick.extra}
        tours[pick.number] = tours[pick.number] | words
        cards.append(tours[pick.number])
    return answer(
        runtime, "The tours are on the screen.", artifact={"tours": {"cards": cards}}, tours=tours
    )


@tool
async def add_tour(tour: Number, words: str, runtime: Runtime) -> Command:
    """Add a tour from the cards to the trip, when the user chose it in words.

    Args:
        tour: Its number.
        words: The exact words of their latest message in which they chose it.
    """
    if not was_said(words, runtime.state["messages"]):
        text = "Not added. The user did not write that. Ask which tour they want."
        return answer(runtime, text)
    cost = await chosen_cost(runtime.context, brief_of(runtime.state))
    text, update = add_to_trip(runtime.state, tour, cost)
    return answer(runtime, text, **update)


@tool
async def remove_tour(tour: Number, runtime: Runtime) -> Command:
    """Remove a tour from the trip, when the user no longer wants it."""
    text, update = remove_from_trip(runtime.state, tour)
    return answer(runtime, text, **update)


TOUR_TOOLS = [search_tours, show_tours, add_tour, remove_tour]


def _same_town(one: str, other: str) -> bool:
    return plain(one.split(",")[0]) == plain(other.split(",")[0])


def _days_in(brief: TripBrief, city: str) -> tuple[date, date]:
    """From coming to a stop to leaving it, by the nights in the note."""
    moves = ride_days(brief.route, brief.departure_date)
    number = next(n for n, stop in enumerate(brief.route) if stop.city == city)
    return [brief.departure_date, *moves][number], [*moves, brief.return_date][number]


def add_to_trip(
    state: dict[str, Any], number: str, variant_cost: Decimal | None
) -> tuple[str, dict[str, Any]]:
    """What the model should know, and what changes in the saved state."""
    saved = (state.get("tours") or {}).get(number)
    if saved is None:
        return f"Not added. There is no {number}.", {}
    card, brief = TourCard.model_validate(saved), brief_of(state)
    if not card.why:
        return f"Not added. Show {number} with show_tours first.", {}
    if card.days > 1 and brief.route:
        return "Not added. A tour with nights on the way fits no route.", {}
    if card.days > 1:
        return _add_long(card, brief)
    numbers = list(dict.fromkeys([*(state.get("outings") or []), number]))
    cost = cost_of(outings_of({**state, "outings": numbers})) + (variant_cost or 0)
    lines = [f"Added {number}, {card.name}. Day tours in the trip: {', '.join(numbers)}."]
    if budget := brief.total_budget():
        what = "The chosen variant with them" if variant_cost else "They alone, without a variant,"
        left = budget - cost
        fits = f"{'within' if left >= 0 else 'OVER'} budget by {abs(left)} PLN"
        lines.append(f"{what} cost {cost} PLN, {fits}.")
    lines.append("If there is a plan of the days, save it again with this tour in it.")
    return " ".join(lines), {"outings": numbers}


def _add_long(card: TourCard, brief: TripBrief) -> tuple[str, dict[str, Any]]:
    if brief.departure_date and brief.return_date:
        longest = (brief.return_date - brief.departure_date).days - 1
        if card.days > longest:
            return f"Not added. The trip has room for {longest} days of a tour at most.", {}
    brief.tour = LongTour(**card.model_dump(include=set(LongTour.model_fields)))
    missing = brief.missing()
    text = (
        f"Added {card.number}, {card.name}. It replaces {card.days - 1} nights at the destination, "
        "so the offers have to be found again. "
        + (f"Ask about: {', '.join(missing)}." if missing else "Call search_offers.")
    )
    return text, {"brief": brief.model_dump(mode="json"), "found": {}, "chosen": False}


def remove_from_trip(state: dict[str, Any], number: str) -> tuple[str, dict[str, Any]]:
    brief, numbers = brief_of(state), list(state.get("outings") or [])
    if brief.tour and brief.tour.number == number:
        brief.tour = None
        text = f"Removed {number}. The nights change, so call search_offers if nothing is missing."
        return text, {"brief": brief.model_dump(mode="json"), "found": {}, "chosen": False}
    if number not in numbers:
        return f"{number} is not in the trip.", {}
    numbers.remove(number)
    text = f"Removed {number}. If there is a plan of the days, save it again without this tour."
    return text, {"outings": numbers}


def _check_words(pick: TourPick, card: TourCard) -> None:
    """The card carries the words of the model, so they must not hide or make up a cost."""
    fees = [text for text in card.excluded if FEES.search(text)]
    if fees and not pick.extra:
        raise ValueError(f"tell in extra that the price does not include: {'; '.join(fees)[:300]}")
    if AMOUNT.search(f"{pick.name} {pick.why}"):
        raise ValueError("no prices in name and why, the card shows them")
    source = {_digits(n) for n in re.findall(r"\d[\d ,.]*", " ".join(card.excluded))}
    made_up = [
        m[0] for m in AMOUNT.finditer(pick.extra or "") if _digits(m[1] or m[2]) not in source
    ]
    if made_up:
        raise ValueError(f"the organiser does not give the amount {made_up[0].strip()}")


def _digits(number: str) -> str:
    return re.sub(r"\D", "", number)


def _line(offer: TourOffer) -> str:
    """One tour for the model. The text comes from outside, so it is cut and kept on one line."""
    rating = f"rating {offer.rating}/5 ({offer.reviews or 0} reviews)" if offer.rating else ""
    parts = [
        _short(offer.name),
        f"{offer.total_price:.0f} PLN, {offer.price_per_person:.0f} each",
        f"{offer.days} days" if offer.days > 1 else _hours(offer.minutes),
        rating or "no reviews",
        "PRIVATE: the price may be for the whole group" if offer.private else "",
        f"listed in {offer.starts_in}: may not start here" if offer.starts_elsewhere else "",
        f"starts {_days(offer)}" if offer.departures else "",
        f"included: {_list(offer.included)}" if offer.included else "",
        f"NOT included: {_list(offer.excluded)}" if offer.excluded else "",
    ]
    return " | ".join(filter(None, parts))


def _hours(minutes: int | None) -> str:
    return f"{minutes // 60}h{minutes % 60:02}" if minutes else ""


def _days(offer: TourOffer) -> str:
    days = [str(d.day) for d in offer.departures]
    return ", ".join(days[:5]) + (" and later" if len(days) > 5 else "")


def _list(texts: list[str]) -> str:
    return "; ".join(_short(text) for text in texts[:MAX_NOTES])


def _short(text: str) -> str:
    return " ".join(text.replace("|", " ").split())[:110]
