"""The three things the model can do. Each one checks what the model sent before using it."""

import uuid
from dataclasses import dataclass
from typing import Any

from langchain.tools import ToolRuntime, tool
from langchain_core.messages import ToolMessage
from langgraph.types import Command
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.finder import Found, Pair, find_offers, is_direct, pair_up
from app.agent.state import BriefChanges, CoalaState, TripBrief, brief_of
from app.models import Proposal
from app.search.engine import SearchEngine
from app.search.providers.base import ProviderError
from app.search.repository import load_offers, save_search
from app.search.schemas import FlightOffer, Segment, StayOffer


@dataclass(frozen=True)
class AgentContext:
    """Things the tools need and the model never sees."""

    engine: SearchEngine
    sessions: async_sessionmaker[AsyncSession]
    conversation_id: uuid.UUID
    user_key: str


Runtime = ToolRuntime[AgentContext, CoalaState]


class Choice(BaseModel):
    flight: str | None = Field(None, description="Flight number from the list, such as F2")
    stay: str = Field(description="Stay number from the list, such as S5")
    why: str = Field(max_length=200, description="One sentence for the user: why this pair")


@tool
async def update_trip_brief(changes: BriefChanges, runtime: Runtime) -> Command:
    """Write what the user said in the trip note. Send only the fields that change."""
    before = brief_of(runtime.state)
    try:
        after = before.updated(changes)
        after.check()
    except ValueError as error:
        details = error.errors() if isinstance(error, ValidationError) else []
        problems = "; ".join(e["msg"] for e in details) or str(error)
        return _answer(runtime, f"Not saved: {problems}. Ask the user or correct it.")
    update: dict[str, Any] = {"brief": after.model_dump(mode="json")}
    if searched_part(before) != searched_part(after):
        # Old offers answer an old question, so their numbers stop working.
        update["found"] = {}
    note = after.model_dump_json(exclude_defaults=True)
    missing = after.missing()
    status = f"Missing: {', '.join(missing)}." if missing else "Complete: call search_offers."
    return _answer(runtime, f"Saved. Trip note: {note}\n{status}", **update)


@tool
async def search_offers(runtime: Runtime) -> Command:
    """Search flights and stays for the trip note. Takes up to a minute."""
    brief = brief_of(runtime.state)
    if missing := brief.missing():
        return _answer(runtime, f"Cannot search yet. Missing: {', '.join(missing)}.")

    def report(text: str) -> None:
        runtime.stream_writer({"status": text})

    try:
        found = await find_offers(runtime.context.engine, brief, report)
    except (ProviderError, ValidationError) as error:
        return _answer(runtime, f"Search failed: {error}")
    offers = [*found.flights, *found.stays]
    async with runtime.context.sessions() as session:
        await save_search(session, "agent", brief, offers, found.warnings)
    if not found.suggestions:
        text = "Nothing found. " + ("No stays." if found.flights else "No flights.")
        return _answer(runtime, "\n".join([text, *found.warnings]), found={})
    numbers = {str(f.id): f"F{i}" for i, f in enumerate(found.flights, 1)}
    numbers |= {str(s.id): f"S{i}" for i, s in enumerate(found.stays, 1)}
    saved = {
        "offers": {number: offer_id for offer_id, number in numbers.items()},
        "airbnb_url": found.airbnb_url,
        "warnings": found.warnings,
    }
    return _answer(runtime, describe(found, numbers, brief), found=saved)


@tool
async def propose_trip(
    sensible: Choice | None,
    comfortable: Choice | None,
    cheapest_why: str,
    runtime: Runtime,
    exclude: list[str] | None = None,
) -> Command:
    """Show the user three variants as cards.

    Args:
        sensible: The best value for money.
        comfortable: The most pleasant one that still makes sense.
        cheapest_why: One sentence about the cheapest variant, which the code picks itself.
        exclude: Numbers the cheapest variant must not use because the user ruled them out.
    """
    found = runtime.state.get("found") or {}
    numbers: dict[str, str] = found.get("offers", {})
    if not numbers:
        return _answer(runtime, "No current offers. Call search_offers first.")
    brief = brief_of(runtime.state)
    async with runtime.context.sessions() as session:
        by_id = await load_offers(session, [uuid.UUID(i) for i in numbers.values()])
        offers = {number: by_id[uuid.UUID(i)] for number, i in numbers.items()}
        allowed = [o for number, o in offers.items() if number not in (exclude or [])]
        pairs = pair_up(
            [o for o in allowed if isinstance(o, FlightOffer)],
            [o for o in allowed if isinstance(o, StayOffer)],
            brief,
        )
        if not pairs:
            return _answer(runtime, "Nothing is left after these exclusions. Search again.")
        cheapest = min(pairs, key=lambda p: p.total)
        variants = [_variant("cheapest", cheapest, cheapest_why)]
        budget_notes = [_budget_note("cheapest", cheapest, brief)]
        for kind, choice in (("sensible", sensible), ("comfortable", comfortable)):
            if choice is None:
                continue
            try:
                pair = _pair(choice, offers, brief)
            except ValueError as error:
                return _answer(runtime, f"Not shown. {kind}: {error}")
            variant = _variant(kind, pair, choice.why)
            if any(_same_offers(variant, shown) for shown in variants):
                return _answer(
                    runtime, f"Not shown. {kind} repeats another variant. Choose other or null."
                )
            variants.append(variant)
            budget_notes.append(_budget_note(kind, pair, brief))
        proposal = Proposal(
            id=uuid.uuid4(),
            conversation_id=runtime.context.conversation_id,
            brief=brief.model_dump(mode="json"),
            variants=variants,
            airbnb_url=found.get("airbnb_url"),
            warnings=found.get("warnings", []),
        )
        session.add(proposal)
        await session.commit()
    text = " ".join(["The cards are on the screen.", *filter(None, budget_notes)])
    return _answer(runtime, text, artifact={"proposal_id": str(proposal.id)})


TOOLS = [update_trip_brief, search_offers, propose_trip]


def _answer(runtime: Runtime, text: str, artifact: Any = None, **update: Any) -> Command:
    message = ToolMessage(text, tool_call_id=runtime.tool_call_id, artifact=artifact)
    return Command(update={"messages": [message], **update})


def searched_part(brief: TripBrief) -> dict[str, Any]:
    return brief.model_dump(exclude={"budget", "budget_per_person", "style"})


def _pair(choice: Choice, offers: dict[str, FlightOffer | StayOffer], brief: TripBrief) -> Pair:
    stay = offers.get(choice.stay)
    if not isinstance(stay, StayOffer):
        raise ValueError(f"there is no stay {choice.stay} in the latest results")
    if brief.transport == "own":
        return Pair(None, stay)
    flight = offers.get(choice.flight or "")
    if not isinstance(flight, FlightOffer):
        raise ValueError(f"there is no flight {choice.flight} in the latest results")
    if flight.dates != (stay.check_in, stay.check_out):
        fits = [
            number
            for number, other in offers.items()
            if isinstance(other, StayOffer) and flight.dates == (other.check_in, other.check_out)
        ]
        raise ValueError(
            f"{choice.flight} and {choice.stay} are for different dates. "
            f"{choice.flight} fits only: {', '.join(fits) or 'no stay'}"
        )
    return Pair(flight, stay)


def _variant(kind: str, pair: Pair, why: str) -> dict[str, Any]:
    return {
        "kind": kind,
        "flight_id": str(pair.flight.id) if pair.flight else None,
        "stay_id": str(pair.stay.id),
        "why": why,
    }


def _budget_note(kind: str, pair: Pair, brief: TripBrief) -> str | None:
    budget = brief.total_budget()
    if budget is None:
        return None
    left = budget - pair.total
    return f"{kind}: {'within' if left >= 0 else 'OVER'} budget by {abs(left)} PLN."


def _same_offers(one: dict[str, Any], other: dict[str, Any]) -> bool:
    return all(one[key] == other[key] for key in ("flight_id", "stay_id"))


def describe(found: Found, numbers: dict[str, str], brief: TripBrief) -> str:
    """A short list for the model instead of the long raw answers from the sources."""
    flights = {numbers[str(f.id)]: f for f in found.flights}
    stays = {numbers[str(s.id)]: s for s in found.stays}
    lines = ["A flight and a stay fit together only within one block of dates."]
    for dates in dict.fromkeys((s.check_in, s.check_out) for s in found.stays):
        lines.append(f"== {dates[0]} to {dates[1]} ==")
        lines += [f"{n} | {_flight_line(f)}" for n, f in flights.items() if f.dates == dates]
        lines += [
            f"{n} | {_stay_line(s)}" for n, s in stays.items() if (s.check_in, s.check_out) == dates
        ]
    lines.append("== Suggested pairs ==")
    for kind, pair in found.suggestions.items():
        ids = [str(o.id) for o in (pair.flight, pair.stay) if o]
        line = f"{kind}: {' + '.join(numbers[i] for i in ids)} = {pair.total} PLN"
        if note := _budget_note(kind, pair, brief):
            line += f" ({note})"
        lines.append(line)
    lines += [f"Warning: {w}" for w in found.warnings]
    return "\n".join(lines)


def _flight_line(offer: FlightOffer) -> str:
    legs = " / ".join(_leg(leg) for leg in (offer.outbound, offer.inbound) if leg)
    carriers = ", ".join(sorted({s.carrier for s in [*offer.outbound, *offer.inbound]}))
    kind = "direct" if is_direct(offer) else "with stops"
    return f"{offer.total_price} PLN | {legs} | {kind} | {_plain(carriers)}"


def _leg(leg: list[Segment]) -> str:
    first, last = leg[0], leg[-1]
    return (
        f"{first.from_airport} {first.departure:%Y-%m-%d %H:%M} -> "
        f"{last.to_airport} {last.arrival:%m-%d %H:%M}"
    )


def _stay_line(offer: StayOffer) -> str:
    parts = [
        f"{offer.total_price} PLN",
        _plain(offer.name),
        f"rating {offer.rating} ({offer.reviews or 0} reviews)" if offer.rating else "no rating",
        f"{offer.stars} stars" if offer.stars else None,
        _plain(offer.location_hint) if offer.location_hint else None,
        _plain(", ".join(offer.amenities[:4])) if offer.amenities else None,
    ]
    return " | ".join(filter(None, parts))


def _plain(text: str) -> str:
    """Names come from outside: keep them on one line and short."""
    return " ".join(text.replace("|", " ").split())[:90]
