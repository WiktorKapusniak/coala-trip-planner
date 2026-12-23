"""Tools for what comes after the offers: matches, the user's choice and the plan of the days."""

import re
import uuid
from datetime import date, datetime, time, timedelta
from typing import Annotated, Any, Literal
from urllib.parse import urlencode

from langchain.tools import tool
from langchain_core.messages import AnyMessage, HumanMessage
from langgraph.types import Command
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.context import AgentContext, Runtime, answer
from app.agent.state import TripBrief, brief_of
from app.models import Proposal, Trip
from app.search.providers.base import ProviderError
from app.search.providers.openfootball import League, Match
from app.search.repository import load_offers
from app.search.schemas import FlightOffer, StayOffer

Kind = Literal["cheapest", "sensible", "comfortable"]
Clock = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
LANDING_TIME = timedelta(minutes=45)
AIRPORT_TIME = timedelta(hours=2)
MAX_RANGE = timedelta(days=62)
# None of the leagues we know plays between these days, whatever the year.
BREAK = ((6, 10), (7, 28))
MATCH_WORD = re.compile(r"\b(mecz|match)", re.IGNORECASE)
AIRPORT_WORD = re.compile(r"lotnisk|airport|a[eé]rop(or|uer)t|flughafen", re.IGNORECASE)
NOT_CONFIRMED = "hour not confirmed, the day may still move by a day or two"


class PlanItem(BaseModel):
    hour: Clock = Field(description="When it starts, such as 09:30")
    what: str = Field(max_length=200, description="What they do, one sentence for the user")
    place: str = Field(max_length=80, description="Real name of the place, to open it on a map")
    match: str | None = Field(
        None, description="Required for a match: its number from find_matches, such as M1"
    )


class PlanDay(BaseModel):
    day: date
    title: str = Field(max_length=80, description="The day in a few words")
    items: Annotated[list[PlanItem], Field(max_length=8)] = Field(
        description="Without the flights: code adds the landing and the flight home itself"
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
    if not _said(words, runtime.state["messages"]):
        text = "Not saved. The user did not write that. Ask which variant they choose."
        return answer(runtime, text)
    text, brief = await save_choice(runtime.context, brief_of(runtime.state), kind)
    return answer(runtime, text, brief=brief.model_dump(mode="json"), chosen=True)


def _said(words: str, messages: list[AnyMessage]) -> bool:
    """The model once chose for the user, so it has to quote them."""
    latest = next(m for m in reversed(messages) if isinstance(m, HumanMessage))
    quote, said = (" ".join(t.casefold().split()) for t in (words, latest.content[-1]["text"]))
    return bool(quote) and quote in said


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
        flight, stay = await _chosen_offers(session, proposal, kind)
    first, last = _time_there(flight, stay)
    lines = [f"Saved: {kind}. They stay at {stay.name}, {stay.location_hint or 'no address'}."]
    if flight:
        lines.append(f"They land {first:%Y-%m-%d %H:%M} and fly home {last:%Y-%m-%d %H:%M}.")
    dates = {"departure_date": stay.check_in, "return_date": stay.check_out, "flex_days": 0}
    return "\n".join(lines), brief.model_copy(update=dates)


@tool
async def save_day_plan(days: list[PlanDay], runtime: Runtime) -> Command:
    """Show and save the plan of all days, from arrival to departure. Replaces the old plan."""
    context = runtime.context
    async with context.sessions() as session:
        trip = await session.get(Trip, context.conversation_id)
        if trip is None:
            return answer(runtime, "Not saved. The user has to choose a variant first.")
        proposal = await session.get_one(Proposal, trip.proposal_id)
        if is_outdated(proposal, brief_of(runtime.state), trip.kind):
            text = "Not saved. The trip note changed after the choice. Search and ask to choose."
            return answer(runtime, text)
        flight, stay = await _chosen_offers(session, proposal, trip.kind)
        matches = runtime.state.get("matches") or {}
        first, last = _time_there(flight, stay)
        try:
            if flight:
                days = without_airports(days)
                first, last = first + LANDING_TIME, last - AIRPORT_TIME
            check_days(days, first, last, matches)
        except ValueError as error:
            return answer(runtime, f"Not saved. {error}")
        plan = build_plan(days, matches, brief_of(runtime.state).destination or "", flight)
        trip.plan = plan
        await session.commit()
    return answer(runtime, "Saved. The plan is on the screen.", artifact={"plan": plan})


PLAN_TOOLS = [find_matches, choose_variant, save_day_plan]


def searched_part(brief: TripBrief) -> dict[str, Any]:
    return brief.model_dump(exclude={"budget", "budget_per_person", "style", "rejected"})


def is_outdated(proposal: Proposal, brief: TripBrief, kind: str) -> bool:
    """Whether the note asks for something else than the cards show. Dates of the variant are fine:
    the note takes them over once the user chooses it."""
    then, now = searched_part(TripBrief.model_validate(proposal.brief)), searched_part(brief)
    variant = next((v for v in proposal.variants if v["kind"] == kind), {})
    if [str(brief.departure_date), str(brief.return_date)] == variant.get("dates"):
        for name in ("departure_date", "return_date", "flex_days"):
            then.pop(name), now.pop(name)
    return then != now


async def _chosen_offers(
    session: AsyncSession, proposal: Proposal, kind: str
) -> tuple[FlightOffer | None, StayOffer]:
    variant = next(v for v in proposal.variants if v["kind"] == kind)
    ids = [uuid.UUID(variant[key]) for key in ("flight_id", "stay_id") if variant[key]]
    offers = await load_offers(session, ids)
    flight = offers[ids[0]] if variant["flight_id"] else None
    return flight, offers[ids[-1]]


def _time_there(flight: FlightOffer | None, stay: StayOffer) -> tuple[datetime, datetime]:
    """From landing to the flight home. Without a flight: both days from morning to night."""
    if flight is None:
        return (
            datetime.combine(stay.check_in, time.min),
            datetime.combine(stay.check_out, time.max),
        )
    return flight.outbound[-1].arrival, flight.inbound[0].departure


def without_airports(days: list[PlanDay]) -> list[PlanDay]:
    """Code adds the flights itself, so the model's own "be at the airport" would come twice."""
    ends = (days[0].day, days[-1].day) if days else ()
    return [
        day.model_copy(update={"items": [i for i in day.items if not AIRPORT_WORD.search(i.place)]})
        if day.day in ends
        else day
        for day in days
    ]


def check_days(
    days: list[PlanDay], first: datetime, last: datetime, matches: dict[str, Any]
) -> None:
    """The model writes the plan, so its dates and hours are checked against the tickets."""
    count = (last.date() - first.date()).days + 1
    wanted = [first.date() + timedelta(days=i) for i in range(count)]
    if [d.day for d in days] != wanted:
        raise ValueError(f"Write exactly these days, in order: {', '.join(map(str, wanted))}")
    for day in days:
        if not day.items and day.day not in (first.date(), last.date()):
            raise ValueError(f"{day.day} is empty")
        hours = [item.hour for item in day.items]
        if hours != sorted(hours):
            raise ValueError(f"Put the items of {day.day} in order of hours")
        for item in day.items:
            match = matches.get(item.match) if item.match else None
            on_this_day = [n for n, m in matches.items() if m["day"] == day.day.isoformat()]
            if match is None and on_this_day and MATCH_WORD.search(item.what):
                raise ValueError(f"'{item.what}' needs match: one of {', '.join(on_this_day)}")
            if item.match and match is None:
                raise ValueError(f"There is no match {item.match}. Call find_matches first")
            if match and match["day"] != day.day.isoformat():
                raise ValueError(f"{item.match} is on {match['day']}, not on {day.day}")
            hour = (match and match["hour"]) or item.hour
            moment = datetime.combine(day.day, time.fromisoformat(hour))
            if not first <= moment <= last:
                raise ValueError(
                    f"'{item.what}' at {day.day} {hour} does not fit: they are free from "
                    f"{first:%Y-%m-%d %H:%M} to {last:%Y-%m-%d %H:%M}, counting time at the airport"
                )


def build_plan(
    days: list[PlanDay], matches: dict[str, Any], city: str, flight: FlightOffer | None
) -> dict[str, Any]:
    """What the screen shows. Links and facts about matches are written by code, not the model."""
    result = []
    for day in days:
        items = []
        for item in day.items:
            match = Match.model_validate(matches[item.match]) if item.match else None
            items.append(
                {
                    "hour": match.hour if match else item.hour,
                    "what": f"{match.home} – {match.away}" if match else item.what,
                    "note": "Godzina niepotwierdzona, dzień może się jeszcze przesunąć"
                    if match and not match.hour
                    else None,
                    "place": item.place,
                    "map_url": _map_url(item.place, city),
                }
            )
        result.append({"day": day.day.isoformat(), "title": day.title, "items": items})
    if flight:
        landing, home = flight.outbound[-1], flight.inbound[0]
        result[0]["items"].insert(
            0, _fact(f"{landing.arrival:%H:%M}", f"Lądowanie, lotnisko {landing.to_airport}")
        )
        result[-1]["items"].append(
            _fact(
                f"{home.departure:%H:%M}",
                f"Odlot do domu, lotnisko {home.from_airport}",
                "Bądź na lotnisku dwie godziny wcześniej",
            )
        )
    return {"days": result}


def _fact(hour: str, what: str, note: str | None = None) -> dict[str, Any]:
    return {"hour": hour, "what": what, "note": note, "place": None, "map_url": None}


def _map_url(place: str, city: str) -> str:
    query = urlencode({"api": 1, "query": f"{place}, {city}"})
    return f"https://www.google.com/maps/search/?{query}"
