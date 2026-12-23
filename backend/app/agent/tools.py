"""The trip note, the search and the cards. Each tool checks what the model sent first."""

import uuid
from typing import Any

from langchain.tools import tool
from langgraph.types import Command
from pydantic import BaseModel, Field, ValidationError

from app.agent.compare import gains
from app.agent.context import Runtime, answer
from app.agent.finder import (
    OFFER_KEYS,
    Found,
    Pair,
    best_left,
    cheapest_stays,
    find_offers,
    good_stays,
    is_direct,
    is_shared,
    kiwi_price,
    pair_up,
    returns_elsewhere,
    splits,
    standard,
    strengths,
)
from app.agent.idea_tools import IDEA_TOOLS, latest_idea, places_shown, with_destination
from app.agent.period import long_weekends
from app.agent.plan_tools import PLAN_TOOLS, searched_part, was_said
from app.agent.state import BriefChanges, TripBrief, brief_of
from app.agent.tour_card import forget_tours
from app.agent.tour_tools import TOUR_TOOLS
from app.models import Proposal
from app.search.engine import SearchEngine
from app.search.providers.base import PlaceError, ProviderError
from app.search.repository import load_offers, save_search
from app.search.schemas import FlightOffer, Segment, StayOffer, TourOffer, Wait


class Choice(BaseModel):
    flight: str | None = Field(None, description="Flight number from the list, such as F2")
    stay: str = Field(description="Stay number from the list, such as S5")
    second_stay: str | None = Field(
        None, description="Only when the note has a tour: the stay after it, such as S9"
    )
    why: str = Field(
        max_length=200,
        description="One sentence for the user: why this pair. Nothing about the price or budget",
    )


@tool
async def update_trip_brief(changes: BriefChanges, runtime: Runtime) -> Command:
    """Write what the user said in the trip note. Send only the fields that change."""
    before = brief_of(runtime.state)
    card = latest_idea(runtime.state, changes.destination) if changes.destination else None
    if changes.agreed and not was_said(changes.agreed, runtime.state["messages"]):
        changes.agreed = None
    try:
        after = before.updated(changes)
        if card:
            after = with_destination(after, card)
        after.check()
    except ValueError as error:
        details = error.errors() if isinstance(error, ValidationError) else []
        problems = "; ".join(e["msg"] for e in details) or str(error)
        return answer(runtime, f"Not saved: {problems}. Ask the user or correct it.")
    try:
        places = await _read_places(runtime.context.engine, before, after)
    except PlaceError as error:
        return answer(runtime, f"Not saved: {error}. Ask the user which city they mean.")
    update: dict[str, Any] = {"brief": after.model_dump(mode="json")}
    if searched_part(before) != searched_part(after):
        # Old offers answer an old question, so their numbers stop working.
        update |= {"found": {}, "chosen": False}
    update |= (gone := forget_tours(before, after))
    if gone and (runtime.state.get("outings") or before.tour):
        places.append("The tours are gone from the trip. Offer to look for them again.")
    if card and not (before.departure_date or before.period or changes.departure_date):
        places.append("The dates come from the card of this place. Tell the user which they are.")
    places += _about_time(changes, after)
    if after.destination is None and (seen := places_shown(runtime.state)):
        places.append(f"Already shown, leave out of new ideas: {'; '.join(seen)}.")
    note = after.model_dump_json(exclude_defaults=True)
    missing = after.missing()
    if missing:
        status = f"Missing: {', '.join(missing)}."
    elif update.get("found", runtime.state.get("found")):
        status = "Nothing to search again: the current offers are still valid."
    else:
        status = "Complete: call search_offers."
    return answer(runtime, "\n".join([f"Saved. Trip note: {note}", *places, status]), **update)


def _about_time(changes: BriefChanges, brief: TripBrief) -> list[str]:
    """What the code made of a loose time, so that the model can say it."""
    period, lines = brief.period, []
    if period is None or not (changes.when or changes.nights):
        return []
    start, end = brief.departure_date, brief.return_date
    if start and end and not period.holds(start, end):
        lines.append(
            f"{brief.nights} nights do not fit between {period.first} and {period.last}. The dates "
            f"are now {start} to {end}: tell the user and ask if that is fine."
        )
    elif start:
        lines.append(
            f"The code looks for the best days between {period.first} and {period.last}, for "
            f"{brief.nights} nights. The trip will not leave this time."
        )
    if changes.when and changes.when.part == "long weekend":
        ahead = "; ".join(f"{first} to {last}" for first, last in long_weekends())
        lines.append(f"Long weekends with a public holiday in Poland: {ahead}.")
        if period.weekend:
            near = min(long_weekends(), key=lambda run: abs(run[0] - period.first))
            lines.append(
                "None of them is in that time, so the code compares ordinary weekends with a day "
                f"off work. Say so, and that the nearest long one is {near[0]} to {near[1]}."
            )
    return lines


@tool
async def search_offers(runtime: Runtime) -> Command:
    """Search flights and stays for the trip note. Takes up to a minute."""
    brief = brief_of(runtime.state)
    if missing := brief.missing():
        return answer(runtime, f"Cannot search yet. Missing: {', '.join(missing)}.")

    def report(text: str) -> None:
        runtime.stream_writer({"status": text})

    try:
        tour = await _tour_of(runtime, brief)
        found = await find_offers(runtime.context.engine, brief, report, tour)
    except (ProviderError, ValidationError) as error:
        return answer(runtime, f"Search failed: {error}")
    offers = [*found.flights, *found.stays]
    async with runtime.context.sessions() as session:
        await save_search(session, "agent", brief, offers, found.warnings)
    if not found.suggestions:
        text = "Nothing found. " + ("No stays." if found.flights else "No flights.")
        lines = [text, *found.warnings, *_nearby_lines(found)]
        return answer(runtime, "\n".join(lines), found={})
    numbers = {str(f.id): f"F{i}" for i, f in enumerate(found.flights, 1)}
    numbers |= {str(s.id): f"S{i}" for i, s in enumerate(found.stays, 1)}
    saved = {
        "offers": {number: offer_id for offer_id, number in numbers.items()},
        "airbnb_url": found.airbnb_url,
        "warnings": found.warnings,
        "other_dates": [_nearby_line(f) for f in found.nearby],
    }
    return answer(runtime, describe(found, numbers, brief), found=saved)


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
        cheapest_why: One sentence about the cheapest variant, which the code picks itself. \
Nothing about the price or budget.
        exclude: Numbers of offers the user ruled out. No variant may use them.
    """
    found = runtime.state.get("found") or {}
    numbers: dict[str, str] = found.get("offers", {})
    if not numbers:
        return answer(runtime, "No current offers. Call search_offers first.")
    brief = brief_of(runtime.state)
    tour = await _tour_of(runtime, brief)
    async with runtime.context.sessions() as session:
        by_id = await load_offers(session, [uuid.UUID(i) for i in numbers.values()])
        offers = {number: by_id[uuid.UUID(i)] for number, i in numbers.items()}
        allowed = [o for number, o in offers.items() if number not in (exclude or [])]
        pairs = pair_up(
            [o for o in allowed if isinstance(o, FlightOffer)],
            [o for o in allowed if isinstance(o, StayOffer)],
            brief,
            tour,
        )
        if not pairs:
            return answer(runtime, "Nothing is left after these exclusions. Search again.")
        cheapest = min(pairs, key=lambda p: p.total)
        variants = [_variant("cheapest", cheapest, cheapest_why)]
        taken = [cheapest]
        budget_notes = [_budget_note("cheapest", cheapest, brief)]
        for kind, choice in (("sensible", sensible), ("comfortable", comfortable)):
            if choice is None:
                continue
            try:
                pair = _pair(choice, offers, brief, tour)
                best = best_left(kind, pairs, taken, brief)
                _check_standard(kind, pair, best, offers, brief)
            except ValueError as error:
                return answer(runtime, f"Not shown. {kind}: {error}")
            variant = _variant(kind, pair, choice.why)
            if any(_same_offers(variant, shown) for shown in variants):
                return answer(
                    runtime, f"Not shown. {kind} repeats another variant. Choose other or null."
                )
            variants.append(variant)
            taken.append(pair)
            budget_notes.append(_budget_note(kind, pair, brief))
            budget_notes.append(_extra_note(kind, pair, cheapest))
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
    if other_dates := found.get("other_dates"):
        text += "\nCheaper on other dates. Tell the user and ask if the trip can move:\n"
        text += "\n".join(other_dates)
    return answer(runtime, text, artifact={"proposal_id": str(proposal.id)})


TOOLS = [
    update_trip_brief,
    *IDEA_TOOLS,
    search_offers,
    propose_trip,
    *TOUR_TOOLS,
    *PLAN_TOOLS,
]


async def _tour_of(runtime: Runtime, brief: TripBrief) -> TourOffer | None:
    """The tour of a few days from the note, with its price on every date."""
    if brief.tour is None:
        return None
    async with runtime.context.sessions() as session:
        return (await load_offers(session, [brief.tour.offer_id]))[brief.tour.offer_id]


def _pair(
    choice: Choice,
    offers: dict[str, FlightOffer | StayOffer],
    brief: TripBrief,
    tour: TourOffer | None,
) -> Pair:
    if tour:
        return _pair_with_tour(choice, offers, brief, tour)
    stay = offers.get(choice.stay)
    if not isinstance(stay, StayOffer):
        raise ValueError(f"there is no stay {choice.stay} in the latest results")
    if brief.transport == "own":
        return Pair(None, stay)
    flight = offers.get(choice.flight or "")
    if not isinstance(flight, FlightOffer):
        raise ValueError(f"there is no flight {choice.flight} in the latest results")
    if flight.tiring:
        raise ValueError(f"{choice.flight} is TIRING, so it can only be the cheapest variant")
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


def _pair_with_tour(
    choice: Choice,
    offers: dict[str, FlightOffer | StayOffer],
    brief: TripBrief,
    tour: TourOffer,
) -> Pair:
    stays = [offers.get(number or "") for number in (choice.stay, choice.second_stay)]
    if not all(isinstance(stay, StayOffer) for stay in stays):
        raise ValueError("give stay and second_stay from the latest results: before and after")
    flight = offers.get(choice.flight or "")
    if brief.transport == "own":
        flight = None
    elif not isinstance(flight, FlightOffer):
        raise ValueError(f"there is no flight {choice.flight} in the latest results")
    elif flight.tiring:
        raise ValueError(f"{choice.flight} is TIRING, so it can only be the cheapest variant")
    allowed = splits(flight, brief, tour)
    if tuple((s.check_in, s.check_out) for s in stays) not in allowed:
        options = " or ".join(
            f"stay {a[0]} to {a[1]} and second_stay {b[0]} to {b[1]}" for a, b in allowed
        )
        raise ValueError(f"these dates do not fit together. Use {options or 'another flight'}")
    return Pair(flight, *stays, tour)


def _check_standard(
    kind: str,
    pair: Pair,
    best: Pair | None,
    offers: dict[str, FlightOffer | StayOffer],
    brief: TripBrief,
) -> None:
    """The model may swap a suggested pair for an equally good one, not for a worse one."""
    if best is None:
        return
    has = strengths(kind, pair, brief)
    lacks = [s for s in strengths(kind, best, brief) if s not in has]
    weaker = standard(kind, pair, brief) < standard(kind, best, brief)
    budget = brief.total_budget()
    too_dear = budget is not None and pair.total <= budget < best.total
    if weaker and not too_dear:
        numbers = {offer.id: number for number, offer in offers.items()}
        ids = " + ".join(numbers[o.id] for o in (best.flight, *best.stays) if o)
        raise ValueError(
            f"{ids} for {best.total} PLN is better, because this one lacks: {', '.join(lacks)}. "
            "Use it, or put its number in exclude if the user ruled it out"
        )


async def _read_places(engine: SearchEngine, before: TripBrief, after: TripBrief) -> list[str]:
    """Catches an island or a wrong country before the search, while it is easy to ask."""
    lines = []
    known = {before.destination, *before.origins}
    for name in filter(None, [after.destination, *after.origins]):
        try:
            if name not in known:
                read_as = await engine.check_place(name)
                if read_as != name:
                    lines.append(f"{name} is read as {read_as}.")
        except PlaceError:
            raise
        except ProviderError:
            break  # The lookup is down. The search will tell if it still is.
    return lines


def _variant(kind: str, pair: Pair, why: str) -> dict[str, Any]:
    dates = [day.isoformat() for day in pair.dates]
    return {"kind": kind, **pair.ids, "why": why, "dates": dates}


def _budget_note(kind: str, pair: Pair, brief: TripBrief) -> str | None:
    budget = brief.total_budget()
    if budget is None:
        return None
    left = budget - pair.total
    return f"{kind}: {'within' if left >= 0 else 'OVER'} budget by {abs(left)} PLN."


def _extra_note(kind: str, pair: Pair, cheapest: Pair) -> str:
    better = ", ".join(gains(pair, cheapest)) or "nothing the code can name"
    return f"{kind} costs {pair.total - cheapest.total} PLN more than cheapest and gives: {better}."


def _same_offers(one: dict[str, Any], other: dict[str, Any]) -> bool:
    return all(one[key] == other[key] for key in OFFER_KEYS)


def describe(found: Found, numbers: dict[str, str], brief: TripBrief) -> str:
    """A short list for the model instead of the long raw answers from the sources."""
    flights = {numbers[str(f.id)]: f for f in found.flights}
    stays = {numbers[str(s.id)]: s for s in found.stays}
    lines = ["A flight and a stay fit together only within one block of dates."]
    if brief.tour:
        lines = [
            f"The tour {brief.tour.name} takes {brief.tour.days} days, so a variant has two stays: "
            "stay until it starts and second_stay from the day it ends. The sums include the tour.",
            *(
                f"{n} | {f.dates[0]} to {f.dates[1]} | {_flight_line(f)}"
                for n, f in flights.items()
            ),
        ]
    for dates in dict.fromkeys((s.check_in, s.check_out) for s in found.stays):
        lines.append(f"== {dates[0]} to {dates[1]} ==")
        if not brief.tour:
            lines += [f"{n} | {_flight_line(f)}" for n, f in flights.items() if f.dates == dates]
        lines += [
            f"{n} | {_stay_line(s)}" for n, s in stays.items() if (s.check_in, s.check_out) == dates
        ]
    lines += _dates_compared(found)
    lines.append("== Suggested pairs ==")
    for kind, pair in found.suggestions.items():
        ids = [str(o.id) for o in (pair.flight, *pair.stays) if o]
        line = f"{kind}: {' + '.join(numbers[i] for i in ids)} = {pair.total} PLN"
        if note := _budget_note(kind, pair, brief):
            line += f" ({note})"
        lines.append(line)
    lines += [f"Warning: {w}" for w in found.warnings]
    lines += _nearby_lines(found)
    return "\n".join(lines)


def _dates_compared(found: Found) -> list[str]:
    """Only the best dates get a second opinion on flights, so other prices would mislead."""
    prices: dict[Any, list[str]] = {}
    for flight in found.flights:
        if price := kiwi_price(flight):
            prices.setdefault(flight.dates, []).append(f"{price:.0f}")
    if len(prices) < 2:
        return []
    stays = cheapest_stays(good_stays(found.stays))
    lines = ["== To compare the dates: use only these prices, they come from the same sources =="]
    for dates, options in prices.items():
        flight = min(map(int, options))
        line = f"{dates[0]} to {dates[1]}: cheapest flight {flight}"
        if stay := stays.get(dates):
            whole = flight + round(stay.total_price)
            line += f" + cheapest stay rated 8.0 or more {stay.total_price:.0f} = {whole}"
        lines.append(f"{line} PLN")
    return lines


def _nearby_lines(found: Found) -> list[str]:
    """Flights that need other dates. They get no numbers, because they fit no stay yet."""
    if not found.nearby:
        return []
    lines = [
        "== Better flights on dates outside the note: ask if the trip can move, and only when they "
        "agree change the note, with their words in agreed =="
    ]
    return lines + [_nearby_line(f) for f in found.nearby]


def _nearby_line(flight: FlightOffer) -> str:
    return f"{flight.dates[0]} to {flight.dates[1]} | {_flight_line(flight)}"


def _flight_line(offer: FlightOffer) -> str:
    legs = " / ".join(_leg(leg) for leg in (offer.outbound, offer.inbound) if leg)
    carriers = ", ".join(sorted({s.carrier for s in [*offer.outbound, *offer.inbound]}))
    waits = [_wait(w) for w in [*offer.outbound_waits, *offer.inbound_waits]]
    kind = "direct" if is_direct(offer) else "; ".join(waits)
    line = f"{offer.total_price} PLN | {legs} | {kind} | {_plain(carriers)}"
    if returns_elsewhere(offer):
        line += f" | HOME TO ANOTHER AIRPORT: {offer.inbound[-1].to_airport}"
    return line


def _wait(wait: Wait) -> str:
    text = f"wait {wait.minutes // 60}h{wait.minutes % 60:02} at {wait.airport}"
    if wait.airport != wait.next_airport:
        text += f", then CHANGE AIRPORT to {wait.next_airport}"
    if wait.overnight:
        text += ", OVERNIGHT"
    return f"TIRING: {text}" if wait.tiring else text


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
        "SHARED FLAT OR HOSTEL" if is_shared(offer) else offer.stay_type,
        f"beach {offer.beach_m} m" if offer.beach_m is not None else None,
        f"centre {offer.centre_m} m" if offer.centre_m is not None else None,
        _plain(offer.location_hint) if offer.location_hint and offer.centre_m is None else None,
        _plain(", ".join(offer.amenities[:4])) if offer.amenities else None,
        _plain(", ".join(offer.conditions)) if offer.conditions else None,
    ]
    return " | ".join(filter(None, parts))


def _plain(text: str) -> str:
    """Names come from outside: keep them on one line and short."""
    return " ".join(text.replace("|", " ").split())[:90]
