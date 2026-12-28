"""Tools for what comes after the offers: matches, the user's choice and the plan of the days."""

import re
from collections.abc import Container, Iterator, Mapping
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from types import MappingProxyType
from typing import Annotated, Any, Literal
from urllib.parse import urlencode

from langchain.tools import tool
from langchain_core.messages import AnyMessage, HumanMessage
from langgraph.types import Command
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.context import AgentContext, Runtime, answer
from app.agent.finder import Dates, Pair, offer_ids
from app.agent.opening import (
    CLOSED,
    NO_SEASON,
    SOURCE,
    Visit,
    add_notes,
    is_open,
    is_season_unknown,
    open_hours,
    ranges,
    said,
    sights_of,
)
from app.agent.road import LEAVE, time_there
from app.agent.route_plan import (
    CAMPER,
    MODES,
    add_towns,
    duration,
    ride_item,
    rides_of,
    road_note,
    stops_for_model,
    with_towns,
)
from app.agent.state import TripBrief, brief_of, searched_part
from app.agent.tour_card import TourCard, outings_of
from app.models import Proposal, Trip
from app.search.places import plain
from app.search.providers.base import ProviderError
from app.search.providers.openfootball import League, Match
from app.search.providers.sights import Sight
from app.search.repository import load_offers
from app.search.schemas import FlightOffer, HireOffer, RideOffer, RoadLeg, RoadOffer

Kind = Literal["cheapest", "sensible", "comfortable"]
Clock = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
LANDING_TIME = timedelta(minutes=45)
AIRPORT_TIME = timedelta(hours=2)
MAX_RANGE = timedelta(days=62)
# None of the leagues we know plays between these days, whatever the year.
BREAK = ((6, 10), (7, 28))
# Each time the model may add another closed place, but it cannot go on like that.
MAX_REFUSALS = 2
# Prices of flights change during the day.
OLD_PRICES = timedelta(hours=3)
MATCH_WORD = re.compile(r"\b(mecz|match)", re.IGNORECASE)
AIRPORT_WORD = re.compile(r"lotnisk|airport|a[eé]rop(or|uer)t|flughafen", re.IGNORECASE)
LANDING, LEAVING = "Lądowanie", "Odlot do domu"
MEALS = {"breakfast": "śniadanie", "lunch": "obiad", "dinner": "kolacja"}
NOT_CONFIRMED = "hour not confirmed, the day may still move by a day or two"


class PlanItem(BaseModel):
    hour: Clock = Field(description="When it starts, such as 09:30")
    what: str = Field(max_length=200, description="What they do, one sentence for the user")
    place: str = Field(max_length=80, description="Real name of the place, to open it on a map")
    match: str | None = Field(
        None, description="Required for a match: its number from find_matches, such as M1"
    )
    tour: str | None = Field(
        None, description="Required for a tour added to the trip: its number, such as T1"
    )
    ride: str | None = Field(
        None,
        description="Required for a move to the next stop of a route: its number, such as X1. The "
        "code writes how long it takes, so what may be short",
    )
    town: str | None = Field(
        None,
        max_length=60,
        description="Only when it is not in the town they stay in: the other one, such as Uppsala",
    )
    can_close: bool = Field(
        False,
        description="true for what has closing days: a museum, gallery, palace, market hall, zoo",
    )
    again: bool = Field(
        False,
        description="true when they come back on purpose to a place from another day: a beach",
    )


class PlanDay(BaseModel):
    day: date
    title: str = Field(max_length=80, description="The day in a few words")
    sight: str | None = Field(
        None,
        max_length=60,
        description="The best known of the places in items of this day, for its photo: the English "
        "name as in Wikipedia, such as Mount Etna. A different one each day. Leave out if there is "
        "none, never give a place from another day",
    )
    items: Annotated[list[PlanItem], Field(max_length=8)] = Field(
        description="Without the flights and the way from home by car: code adds them itself"
    )


@tool
async def find_matches(
    league: League, team: str, runtime: Runtime, start: date | None = None, end: date | None = None
) -> Command:
    """Find football matches of one team in the official league schedule. Cups are not included.

    Args:
        league: en.1 Premier League, en.2 Championship, es.1 La Liga, de.1 Bundesliga,
            it.1 Serie A, fr.1 Ligue 1, nl.1 Eredivisie, pt.1 Primeira Liga.
        team: Club name in its own language, such as Barcelona or Bayern München.
        start: First day to check. Leave out to use the dates from the trip note.
        end: Last day to check.
    """
    brief = brief_of(runtime.state)
    start, end = start or brief.departure_date, end or brief.return_date
    if not start or not end or not timedelta() <= end - start <= MAX_RANGE:
        return answer(runtime, "Give start and end, at most two months apart.")
    if BREAK[0] <= (start.month, start.day) and (end.month, end.day) <= BREAK[1]:
        text = (
            "The leagues have their summer break then, so there is certainly no league match. A "
            "tour of the stadium is possible instead. Friendly matches are not in this source."
        )
        return answer(runtime, text)
    runtime.stream_writer({"status": "Sprawdzam terminarz meczów"})
    try:
        found = await runtime.context.fixtures.search(league, team, start, end)
    except ProviderError as error:
        return answer(runtime, f"Unknown: {error}. Do not guess any match.")
    if not found:
        text = f"No league matches of this team from {start} to {end}. Do not guess any."
        return answer(runtime, text)
    known = dict(runtime.state.get("matches") or {})
    lines = []
    for match in found:
        saved = match.model_dump(mode="json")
        number = next((n for n, m in known.items() if m == saved), f"M{len(known) + 1}")
        known[number] = saved
        hour = match.hour or NOT_CONFIRMED
        teams = f"{match.home} - {match.away}"
        lines.append(f"{number} | {match.day} | {hour} | {teams} | {_where(match)}")
    return answer(runtime, "\n".join(lines), matches=known)


def _where(match: Match) -> str:
    return f"{match.home} is at home, so it is played there. {match.away} plays away"


@tool
async def choose_variant(kind: Kind, words: str, runtime: Runtime) -> Command:
    """Save the variant the user has chosen from the latest cards.

    Args:
        kind: The variant they chose.
        words: The exact words of their latest message in which they chose it.
    """
    if not was_said(words, runtime.state["messages"]):
        text = "Not saved. The user did not write that. Ask which variant they choose."
        return answer(runtime, text)
    text, brief = await save_choice(runtime.context, brief_of(runtime.state), kind)
    return answer(runtime, text, brief=brief.model_dump(mode="json"), chosen=True)


def was_said(words: str, messages: list[AnyMessage]) -> bool:
    """The model once chose for the user, so it has to quote them."""
    latest = next(m for m in reversed(messages) if isinstance(m, HumanMessage))
    quote, said = (" ".join(t.casefold().split()) for t in (words, latest.content[-1]["text"]))
    return bool(quote) and quote in said


# How the last letter of a name changes: w Pradze, w Madrycie, w Majorce.
SOFTER = {"g": "dz", "k": "c", "t": "c", "d": "dz", "r": "rz"}


def was_named(city: str, messages: list[AnyMessage]) -> bool:
    """Whether the user wrote the name of a town, in any form: "w Pradze" is Praga."""
    names = re.findall(r"\w+", plain(city.split(",")[0]))
    long = [form for name in names if len(name) > 3 for form in _forms(name)]
    # An ending has up to three letters, so "bardzo" is not Bari and "male" is not Malaga.
    name = "|".join([rf"(?:{'|'.join(long)})\w{{0,3}}"] if long else map(re.escape, names))
    said = (plain(m.content[-1]["text"]) for m in messages if isinstance(m, HumanMessage))
    return any(re.search(rf"\b(?:{name})\b", text) for text in said)


def _forms(name: str) -> set[str]:
    """What stays the same in all the cases of a Polish name, without the marks over letters."""
    stem = name[:-1] if name[-1] in "ay" or name.endswith("no") else name
    forms = {stem}
    if softer := SOFTER.get(stem[-1]):
        forms.add(stem[:-1] + softer)
    if name.endswith("en"):  # Wieden, do Wiednia
        forms.add(name[:-2] + "n")
    return forms


async def save_choice(context: AgentContext, brief: TripBrief, kind: Kind) -> tuple[str, TripBrief]:
    """Saves the choice. Returns what the model should know about it and the note with its dates.

    With flexible dates the variant is often on other days than the note said so far.
    """
    async with context.sessions() as session:
        proposal = await session.scalar(
            select(Proposal)
            .where(Proposal.conversation_id == context.conversation_id)
            .order_by(Proposal.created_at.desc())
            .limit(1)
        )
        if proposal is None:
            return "Nothing to choose from yet. Show variants with propose_trip.", brief
        if kind not in {variant["kind"] for variant in proposal.variants}:
            return f"The latest cards have no {kind} variant.", brief
        if is_outdated(proposal, brief, kind):
            return "The trip note changed after these cards. Search again first.", brief
        # A new choice replaces the old one. Its plan goes too, because the hours may differ.
        await session.merge(
            Trip(
                conversation_id=context.conversation_id,
                proposal_id=proposal.id,
                kind=kind,
                plan=None,
            )
        )
        await session.commit()
        chosen = await _chosen_offers(session, proposal, kind)
    first, last = _time_there(chosen)
    where = [f"{s.name}, {s.location_hint or 'no address'}" for s in chosen.stays]
    lines = [f"Saved: {kind}. They stay at {where[0]}."]
    if chosen.more:
        lines = [f"Saved: {kind}. The route:", *stops_for_model(chosen)]
    if chosen.after:
        lines.append(
            f"The tour starts {chosen.stay.check_out} and ends {chosen.after.check_in}. "
            f"Then they stay at {where[1]}."
        )
    if chosen.flight:
        lines.append(f"They land {first:%Y-%m-%d %H:%M} and fly home {last:%Y-%m-%d %H:%M}.")
    if chosen.hire:
        lines.append(
            f"They take the hired car {chosen.hire.start:%Y-%m-%d %H:%M} at the airport and give "
            f"it back {chosen.hire.end:%Y-%m-%d %H:%M}. The code adds both to the plan. Plan day "
            "trips by car, and say where to park when it is hard."
        )
    if chosen.road and chosen.road.from_home:
        lines.append(
            f"They drive from {chosen.road.legs[0].start}, get there about {first:%Y-%m-%d %H:%M} "
            f"and leave for home about {last:%Y-%m-%d %H:%M}. The code adds both to the plan."
        )
    if (age := datetime.now(UTC) - proposal.created_at) > OLD_PRICES:
        lines.append(
            f"The prices were checked {age // timedelta(hours=1)} hours ago and may be different "
            "now. Say so in a few words and offer to check them again."
        )
    start, end = chosen.note_dates
    dates = {"departure_date": start, "return_date": end, "flex_days": 0}
    return "\n".join(lines), brief.model_copy(update=dates)


@tool
async def save_day_plan(days: list[PlanDay], runtime: Runtime) -> Command:
    """Show and save the plan of the days, from arrival to departure.

    Args:
        days: The first time all of them. To correct a plan that was not saved or to change a \
saved one, send only the days that change, each of them whole: the others stay as they are.
    """
    context = runtime.context
    async with context.sessions() as session:
        trip = await session.get(Trip, context.conversation_id)
        if trip is None:
            return answer(runtime, "Not saved. The user has to choose a variant first.")
        proposal = await session.get_one(Proposal, trip.proposal_id)
        if is_outdated(proposal, brief_of(runtime.state), trip.kind):
            text = "Not saved. The trip note changed after the choice. Search and ask to choose."
            return answer(runtime, text)
        chosen = await _chosen_offers(session, proposal, trip.kind)
        matches = runtime.state.get("matches") or {}
        outings = {card.number: card for card in outings_of(runtime.state)}
        first, last = _time_there(chosen)
        brief = brief_of(runtime.state)
        away = tour_days(chosen, brief.tour.name if brief.tour else "")
        choice = f"{proposal.id} {trip.kind}"
        days = _with_draft(runtime.state.get("draft"), choice, days, (first.date(), last.date()))
        draft = {"choice": choice, "days": [day.model_dump(mode="json") for day in days]}
        if chosen.flight:
            days = without_airports(days)
            first, last = first + LANDING_TIME, last - AIRPORT_TIME
        if (hire := chosen.hire) and first.date() == hire.start.date():
            first = max(first, hire.start)
        if hire and last.date() == hire.end.date():
            last = min(last, hire.end)
        # The organiser decides about the days of a longer tour, so code writes them.
        days = with_both_ends([d for d in days if d.day not in away], first, last)
        # Everything that is wrong at once, so that one correction is enough.
        problems, notes, unsure = [], {}, []
        try:
            check_days(days, first, last, matches, outings, away)
        except ValueError as error:
            problems.append(str(error))
        try:
            days = with_towns(days, chosen)
            notes, closed, unsure = await _check_hours(runtime, days, brief.destination or "")
            problems += closed
        except ValueError as error:
            problems.append(str(error))
        if problems:
            text = (
                f"Not saved. {'. '.join(problems)}. Send only the days you change, the others are "
                "kept"
            )
            return answer(runtime, text, draft=draft)
        plan = build_plan(
            days,
            matches,
            brief.destination or "",
            chosen.flight,
            outings,
            away,
            rides_of(chosen),
            camper=brief.transport == "camper",
        )
        if chosen.hire:
            add_hire(plan, chosen.hire)
        if chosen.road and chosen.road.from_home:
            add_way_from_home(plan, chosen.road)
        add_towns(plan, chosen)
        add_notes(plan, notes)
        trip.plan = plan
        await session.commit()
    lines = ["Saved. The plan is on the screen.", *unsure]
    return answer(runtime, "\n".join(lines), artifact={"plan": plan}, draft=draft)


def _with_draft(
    draft: dict[str, Any] | None, choice: str, days: list[PlanDay], dates: Dates
) -> list[PlanDay]:
    """The days the model has just sent, and from its last plan those it did not send."""
    kept = draft["days"] if draft and draft["choice"] == choice else []
    known = {day.day: day for day in (*map(PlanDay.model_validate, kept), *days)}
    return [known[day] for day in sorted(known) if dates[0] <= day <= dates[1]]


async def _check_hours(
    runtime: Runtime, days: list[PlanDay], city: str
) -> tuple[dict[Visit, str], list[str], list[str]]:
    """Notes about the opening hours, what has to change because it is closed, and what the model
    should say. The map may be wrong, so what it has heard already is saved with a warning."""
    visits = [
        (day.day, item) for day in days for item in day.items if item.can_close and not item.tour
    ]
    if not visits:
        return {}, [], []
    runtime.stream_writer({"status": "Sprawdzam godziny otwarcia"})
    places = ((item.place, item.town or city) for _, item in visits)
    sights = await sights_of(places, runtime.context.engine.sight)
    told = _told_closed(runtime.state["messages"])
    notes, closed, unsure = {}, [], []
    for day, item in visits:
        sight = sights.get((item.place, item.town or city))
        hours = open_hours(sight, day) if sight else None
        if hours is None:
            continue
        if not hours and is_season_unknown(sight, day):
            notes[day, item.hour, item.place] = NO_SEASON
            unsure.append(
                f"The map has no hours of {item.place} for that time of the year ({sight.hours}). "
                "It may be closed for the season: tell the user to check."
            )
            continue
        notes[day, item.hour, item.place] = f"{said(hours).capitalize()} {SOURCE}"
        if not is_open(hours, time.fromisoformat(item.hour)):
            notes[day, item.hour, item.place] += ", sprawdź przed wyjściem"
            wrong = f"{item.place} on {day:%A} {day} at {item.hour} ({sight.hours})"
            if not any(wrong in text for text in told):
                closed.append(f"{wrong}, {_when_open(sight, [d.day for d in days])}")
    if not closed or len(told) >= MAX_REFUSALS:
        return notes, [], unsure
    advice = "Move them to a day and an hour when they are open, or put something else there"
    return notes, [f"{CLOSED}: {'; '.join(closed)}. {advice}"], unsure


def _when_open(sight: Sight, days: list[date]) -> str:
    """The model cannot always read the notation of the map, so it gets the days of this trip."""
    hours = {day: open_hours(sight, day) for day in days}
    known = [f"{day} {ranges(found)}" for day, found in hours.items() if found]
    return f"open {', '.join(known)}" if known else "closed on every day of this trip"


def _told_closed(messages: list[AnyMessage]) -> list[str]:
    """What the model has heard about closed places since the last message of the user."""
    told = []
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            break
        if CLOSED in message.text:
            told.append(message.text)
    return told


PLAN_TOOLS = [find_matches, choose_variant, save_day_plan]


def is_outdated(proposal: Proposal, brief: TripBrief, kind: str) -> bool:
    """Whether the note asks for something else than the cards show. Dates of the variant are fine:
    the note takes them over once the user chooses it."""
    then, now = searched_part(TripBrief.model_validate(proposal.brief)), searched_part(brief)
    variant = next((v for v in proposal.variants if v["kind"] == kind), {})
    if [str(brief.departure_date), str(brief.return_date)] == variant.get("dates"):
        for name in ("departure_date", "return_date", "flex_days", "period", "nights"):
            then.pop(name), now.pop(name)
    return then != now


async def _chosen_offers(session: AsyncSession, proposal: Proposal, kind: str) -> Pair:
    variant = next(v for v in proposal.variants if v["kind"] == kind)
    return Pair.of(variant, await load_offers(session, offer_ids([variant])))


async def chosen_cost(context: AgentContext, brief: TripBrief) -> Decimal | None:
    """What the chosen variant costs, or None when nothing valid is chosen."""
    async with context.sessions() as session:
        trip = await session.get(Trip, context.conversation_id)
        if trip is None:
            return None
        if is_outdated(await session.get_one(Proposal, trip.proposal_id), brief, trip.kind):
            return None
        return await cost_of_trip(session, trip)


async def cost_of_trip(session: AsyncSession, trip: Trip) -> Decimal:
    proposal = await session.get_one(Proposal, trip.proposal_id)
    return (await _chosen_offers(session, proposal, trip.kind)).total


def _time_there(chosen: Pair) -> tuple[datetime, datetime]:
    """From landing to the flight home, or between the ways from home and back by car. When nobody
    knows how they travel: both days from morning to night."""
    if chosen.road and chosen.road.from_home:
        return time_there(chosen.road)
    if chosen.flight is None:
        first, last = chosen.dates
        return datetime.combine(first, time.min), datetime.combine(last, time.max)
    return chosen.flight.outbound[-1].arrival, chosen.flight.inbound[0].departure


def tour_days(chosen: Pair, name: str) -> dict[date, dict[str, Any]]:
    """The days of a longer tour, in the words of the organiser."""
    tour = chosen.tour
    if tour is None:
        return {}
    days = {}
    for number in range(tour.days):
        day = chosen.stay.check_out + timedelta(days=number)
        told = tour.itinerary[number] if tour.itinerary else None
        what = told.title if told else "Program dnia ustala organizator"
        note = f"W cenie: {_meals(told.meals)}" if told and told.meals else None
        title = f"{name}, dzień {number + 1} z {tour.days}"
        items = [_fact(None, what, note)]
        days[day] = {"day": day.isoformat(), "title": title, "items": items}
    return days


def without_airports(days: list[PlanDay]) -> list[PlanDay]:
    """Code adds the flights itself, so the model's own "be at the airport" would come twice."""
    ends = (days[0].day, days[-1].day) if days else ()
    return [
        day.model_copy(update={"items": [i for i in day.items if not AIRPORT_WORD.search(i.place)]})
        if day.day in ends
        else day
        for day in days
    ]


def with_both_ends(days: list[PlanDay], first: datetime, last: datetime) -> list[PlanDay]:
    """Often nothing fits on the day of a flight, so the model leaves it out. It is no reason to
    write the whole plan again."""
    known = {day.day for day in days}
    ends = {first.date(): "Przyjazd", last.date(): "Powrót do domu"}
    missing = [PlanDay(day=d, title=title, items=[]) for d, title in ends.items() if d not in known]
    return sorted([*days, *missing], key=lambda d: d.day)


def _repeats(days: list[PlanDay]) -> Iterator[str]:
    seen: dict[str, tuple[str, list[date]]] = {}
    for day in days:
        # Twice on one day is a walk back, not a repeat.
        for place, item in {plain(i.place): i for i in day.items}.items():
            if not (item.again or item.tour or item.match or item.ride):
                seen.setdefault(place, (item.place, []))[1].append(day.day)
    repeated = [
        f"{name} on {', '.join(map(str, d[1:]))}, already on {d[0]}"
        for name, d in seen.values()
        if len(d) > 1
    ]
    if repeated:
        yield (
            f"Repeated: {'; '.join(repeated)}. Leave the first day as it is and put something "
            "else on the later one, or again: true if they really come back"
        )


def check_days(
    days: list[PlanDay],
    first: datetime,
    last: datetime,
    matches: dict[str, Any],
    outings: dict[str, TourCard],
    away: Container[date] = (),
) -> None:
    """The model writes the plan, so its dates and hours are checked against the tickets.

    Raises ValueError with everything that is wrong: with one problem at a time the model wrote
    the whole plan three times.
    """
    count = (last.date() - first.date()).days + 1
    dates = [first.date() + timedelta(days=i) for i in range(count)]
    wanted = [day for day in dates if day not in away]
    known = [d.day for d in days]
    if missing := [day for day in wanted if day not in known]:
        raise ValueError(f"These days are missing: {', '.join(map(str, missing))}")
    if known != wanted:
        raise ValueError(f"Write exactly these days, in order: {', '.join(map(str, wanted))}")
    problems = [
        *(problem for day in days for problem in _day_problems(day, first, last, matches)),
        *(problem for day in days for problem in _outing_problems(day, last, outings)),
        *_repeats(days),
    ]
    planned = [item.tour for day in days for item in day.items if item.tour]
    problems += [
        f"{number}, {card.name}, has to be in the plan exactly once"
        for number, card in outings.items()
        if planned.count(number) != 1
    ]
    if problems:
        raise ValueError(". ".join(problems))


def _day_problems(
    day: PlanDay, first: datetime, last: datetime, matches: dict[str, Any]
) -> Iterator[str]:
    if not day.items and day.day not in (first.date(), last.date()):
        yield f"{day.day} is empty"
    hours = [item.hour for item in day.items]
    if hours != sorted(hours):
        yield f"Put the items of {day.day} in order of hours"
    on_this_day = [n for n, m in matches.items() if m["day"] == day.day.isoformat()]
    for item in day.items:
        match = matches.get(item.match) if item.match else None
        if match is None and on_this_day and MATCH_WORD.search(item.what):
            yield f"'{item.what}' needs match: one of {', '.join(on_this_day)}"
        if item.match and match is None:
            yield f"There is no match {item.match}. Call find_matches first"
        if match and match["day"] != day.day.isoformat():
            yield f"{item.match} is on {match['day']}, not on {day.day}"
        hour = (match and match["hour"]) or item.hour
        moment = datetime.combine(day.day, time.fromisoformat(hour))
        if not first <= moment <= last:
            yield (
                f"'{item.what}' at {day.day} {hour} does not fit: they are free from "
                f"{first:%Y-%m-%d %H:%M} to {last:%Y-%m-%d %H:%M}, counting the way and the airport"
            )


def _outing_problems(day: PlanDay, last: datetime, outings: dict[str, TourCard]) -> Iterator[str]:
    for place, item in enumerate(day.items):
        if item.tour is None:
            continue
        if (card := outings.get(item.tour)) is None:
            yield f"{item.tour} is not in the trip. The user has to add it first"
            continue
        start = datetime.combine(day.day, time.fromisoformat(item.hour))
        end = start + timedelta(minutes=card.minutes or 0)
        if end > last:
            yield f"{item.tour} would end {end:%Y-%m-%d %H:%M}, but they leave earlier"
        for later in day.items[place + 1 :]:
            if datetime.combine(day.day, time.fromisoformat(later.hour)) < end:
                yield (
                    f"{item.tour} takes until {end:%H:%M} on {day.day}, so '{later.what}' at "
                    f"{later.hour} does not fit"
                )


def build_plan(
    days: list[PlanDay],
    matches: dict[str, Any],
    city: str,
    flight: FlightOffer | None,
    outings: dict[str, TourCard],
    away: dict[date, dict[str, Any]],
    rides: Mapping[str, RideOffer] = MappingProxyType({}),
    camper: bool = False,
) -> dict[str, Any]:
    """What the screen shows. Links and facts about matches are written by code, not the model."""
    result = []
    for day in days:
        items = []
        for item in day.items:
            if item.tour:
                items.append(_outing(item, outings[item.tour], item.town or city))
                continue
            if item.ride:
                items.append(ride_item(rides[item.ride], item.hour, camper))
                continue
            match = Match.model_validate(matches[item.match]) if item.match else None
            items.append(
                {
                    "hour": match.hour if match else item.hour,
                    "what": f"{match.home} – {match.away}" if match else item.what,
                    "note": "Godzina niepotwierdzona, dzień może się jeszcze przesunąć"
                    if match and not match.hour
                    else None,
                    "place": item.place,
                    "map_url": _map_url(item.place, item.town or city),
                }
            )
        about = {"day": day.day.isoformat(), "title": day.title, "sight": day.sight}
        result.append(about | {"items": items})
    result = sorted([*result, *away.values()], key=lambda d: d["day"])
    if flight:
        landing, home = flight.outbound[-1], flight.inbound[0]
        result[0]["items"].insert(
            0, _fact(f"{landing.arrival:%H:%M}", f"{LANDING}, lotnisko {landing.to_airport}")
        )
        result[-1]["items"].append(
            _fact(
                f"{home.departure:%H:%M}",
                f"{LEAVING}, lotnisko {home.from_airport}",
                "Bądź na lotnisku dwie godziny wcześniej",
            )
        )
    return {"days": result}


def add_way_from_home(plan: dict[str, Any], road: RoadOffer) -> None:
    there, back = road.legs[0], road.legs[-1]
    reached, leaving = time_there(road)
    at = f"na miejscu około {reached:%H:%M}"
    if (reached.hour, reached.minute) == (23, 59):
        at = "to za dużo na jeden dzień, zaplanuj nocleg po drodze"
    plan["days"][0]["items"].insert(
        0, _fact(f"{LEAVE:%H:%M}", _way(there, road), f"{road_note(there)}, {at}") | {"ride": "car"}
    )
    plan["days"][-1]["items"].append(
        _fact(f"{leaving:%H:%M}", _way(back, road), road_note(back)) | {"ride": "car"}
    )


def add_hire(plan: dict[str, Any], hire: HireOffer) -> None:
    """After the landing and before the flight home. At night the car may wait until the next day,
    and then it is in the plan of that day."""
    days = {day["day"]: day["items"] for day in plan["days"]}
    if (items := days.get(hire.start.date().isoformat())) is not None:
        note = f"{hire.name} lub podobne, {hire.seller}. Weź kartę kredytową na kaucję"
        taking = _fact(f"{hire.start:%H:%M}", f"Odbiór auta, lotnisko {hire.pickup}", note)
        landed = bool(items) and items[0]["what"].startswith(LANDING)
        items.insert(1 if landed else 0, taking | {"ride": "car"})
    if (items := days.get(hire.end.date().isoformat())) is not None:
        note = "Zatankuj przed oddaniem i zrób zdjęcia auta"
        giving = _fact(f"{hire.end:%H:%M}", f"Zwrot auta, lotnisko {hire.dropoff}", note)
        leaves = bool(items) and items[-1]["what"].startswith(LEAVING)
        items.insert(len(items) - 1 if leaves else len(items), giving | {"ride": "car"})


def _way(leg: RoadLeg, road: RoadOffer) -> str:
    by = CAMPER if road.vehicle == "camper" else MODES["car"]
    return f"{by}: {leg.start.split(',')[0]} – {leg.end.split(',')[0]}"


def _meals(text: str) -> str:
    """ "Breakfast, Dinner" -> "śniadanie, kolacja" """
    return ", ".join(MEALS.get(meal.lower(), meal) for meal in re.split(r"\s*,\s*", text))


def _outing(item: PlanItem, card: TourCard, city: str) -> dict[str, Any]:
    """The seller confirms the hour, so the plan must not look more certain than it is."""
    hours = f"Trwa do {duration(card.minutes)}. " if card.minutes else ""
    # An address says more than the name of a sight, and it already has the city.
    where = card.meeting_point
    return {
        "hour": item.hour,
        "what": card.name,
        "note": f"{hours}Godzinę i miejsce startu potwierdź przy rezerwacji",
        "place": where or item.place,
        "map_url": _map_url(where or item.place, "" if where else city),
    }


def _fact(hour: str | None, what: str, note: str | None = None) -> dict[str, Any]:
    return {"hour": hour, "what": what, "note": note, "place": None, "map_url": None}


def _map_url(place: str, city: str) -> str:
    query = urlencode({"api": 1, "query": ", ".join(filter(None, [place, city]))})
    return f"https://www.google.com/maps/search/?{query}"
