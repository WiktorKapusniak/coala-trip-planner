"""The trip note, the search and the cards. Each tool checks what the model sent first."""

import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from langchain.tools import tool
from langgraph.types import Command
from pydantic import BaseModel, Field, ValidationError

from app.agent.compare import cautions, gains
from app.agent.context import Runtime, answer
from app.agent.explorer import Idea
from app.agent.finder import (
    LISTS,
    OFFER_KEYS,
    Found,
    Pair,
    best_for,
    cheapest_stays,
    find_more_stays,
    find_offers,
    fits_budget,
    flight_gains,
    good_stays,
    has_good_stay,
    is_direct,
    is_shared,
    kiwi_price,
    pair_up,
    repeats,
    returns_elsewhere,
    same_unpriced,
    shortlist,
    splits,
    standard,
    strengths,
    with_hire,
    with_road,
)
from app.agent.hire import find_hires, hire_for
from app.agent.idea_tools import (
    IDEA_TOOLS,
    just_shown,
    latest_idea,
    places_shown,
    priced_part,
    to_recheck,
    with_destination,
    with_old_prices,
)
from app.agent.period import long_weekends
from app.agent.plan_tools import PLAN_TOOLS, was_named, was_said
from app.agent.profile import note_rejected, remember
from app.agent.road import find_road
from app.agent.route import LONG_DAY, nights_of, ride_days, route_pairs, usable_rides
from app.agent.route_finder import find_route_offers
from app.agent.route_tools import ROUTE_TOOLS
from app.agent.savings_tools import SAVINGS_TOOLS, better_time
from app.agent.school import lessons_lost, may_be_winter_break
from app.agent.settled import choose_first, had_a_choice, nights_on_the_way, sleep_on_the_way
from app.agent.state import (
    BriefChanges,
    TripBrief,
    brief_of,
    places_of,
    savings_hint,
    searched_part,
)
from app.agent.tour_card import forget_tours
from app.agent.tour_tools import TOUR_TOOLS
from app.models import Proposal
from app.search.engine import SearchEngine
from app.search.providers.base import PlaceError, ProviderError
from app.search.repository import AnyOffer, load_offers, load_searches, save_search
from app.search.schemas import (
    FlightOffer,
    HireOffer,
    RideOffer,
    RoadOffer,
    Segment,
    StayOffer,
    TourOffer,
    Wait,
)

# Fewer well rated hotels than this are not worth showing before looking further.
ENOUGH_HOTELS = 3
# What a variant has besides the numbered offers.
EXTRAS = ("tour_id", "road_id", "hire_id")


class Choice(BaseModel):
    flight: str | None = Field(None, description="Flight number from the list, such as F2")
    stay: str | None = Field(None, description="Stay number from the list, such as S5")
    second_stay: str | None = Field(
        None, description="Only when the note has a tour: the stay after it, such as S9"
    )
    stays: list[str] | None = Field(
        None, description="Only on a route, instead of stay: one for every stop, in order"
    )
    rides: list[str] | None = Field(
        None,
        description="Only on a route: one ride for every move, in order, such as X2. Leave out to "
        "keep the ones the search suggested",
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
    too_early = changes.destination and not before.destination and just_shown(runtime.state)
    if too_early:
        changes, card = changes.model_copy(update={"destination": None}), None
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
        advice = (
            "The note needs a town. For a region, an island group or a country call propose_routes "
            "with two or three routes when they want small towns, to see the region or to have a "
            "car there. For lying on a beach or a short stay choose the best base yourself, such "
            "as Svolvær for Lofoten, and say which one you took. Ask only when you do not know "
            "what they mean."
        )
        refused = f"Not saved: {error}. {advice}"
        if not changes.destination or changes.route or before.destination:
            return answer(runtime, refused)
        # The first message often says everything at once. Without this one wrong word lost the
        # start and the people too, and the next tool asked for them again.
        changes = changes.model_copy(update={"destination": None})
        after = before.updated(changes)
        try:
            places = await _read_places(runtime.context.engine, before, after)
        except PlaceError:
            return answer(runtime, refused)
        places.append(f"The destination is NOT saved, the rest is: {error}. {advice}")
    async with runtime.context.sessions() as session:
        await note_rejected(session, runtime.context.user_key, before, after)
    update: dict[str, Any] = {"brief": after.model_dump(mode="json")}
    update |= out_of_date(runtime.state, before, after)
    if "outings" in update and (runtime.state.get("outings") or before.tour):
        places.append("The tours are gone from the trip. Offer to look for them again.")
    if card and not (before.departure_date or before.period or changes.departure_date):
        places.append("The dates come from the card of this place. Tell the user which they are.")
    places += _about_time(changes, after)
    if after.destination is None and (seen := places_shown(runtime.state)):
        places.append(f"Already shown, leave out of new ideas: {'; '.join(seen)}.")
        if update.get("ideas") and to_recheck(update["ideas"], seen, after):
            places.append(
                "Their prices are for the old note. Call recheck_destinations before you look for "
                "new places: some of them may be cheaper now."
            )
    people = [note.adults and note.adults + len(note.children_ages) for note in (before, after)]
    if people[0] and people[0] != people[1] and after.budget and not after.budget_per_person:
        if "budget" not in changes.model_fields_set:
            places.append(
                f"The budget of {after.budget} PLN is for all of them and was given for "
                f"{people[0]}. Ask what it is for {people[1]}."
            )
    if update.get("routes") == {} and runtime.state.get("routes"):
        places.append("The routes on the screen have old prices. Call propose_routes again.")
    own_pick = _is_own_pick(runtime.state, changes, before, card)
    if own_pick:
        places.append(
            f"The user has not named {after.destination}, you picked it. When they want small "
            "towns, to see a region or to have a car there, let them choose: call propose_routes "
            "now, with two or three routes, and stay in the small towns when they like those. For "
            "one base say why this one."
        )
    if after.route and after.route != before.route:
        if [s.nights for s in after.route] != [s.nights for s in changes.route or after.route]:
            places.append("The nights of the stops were fitted to the length of the trip.")
        if before.tour:
            places.append("A tour with nights on the way does not fit a route, so it is gone.")
    note = after.model_dump_json(exclude_defaults=True)
    missing = after.missing()
    if too_early:
        status = (
            "The destination is NOT saved: the user has only now got the cards and has not chosen "
            "a place. Write about them, ask which one appeals, and end your answer."
        )
    elif missing:
        status = f"Missing: {', '.join(missing)}."
    elif update.get("found", runtime.state.get("found")):
        status = "Nothing to search again: the current offers are still valid."
    elif advice := choose_first(runtime.state, after):
        status = advice
    elif own_pick:
        status = "Complete: call propose_routes for such a trip, search_offers for any other."
    else:
        status = "Complete: call search_offers."
    return answer(runtime, "\n".join([f"Saved. Trip note: {note}", *places, status]), **update)


def _is_own_pick(
    state: dict[str, Any], changes: BriefChanges, before: TripBrief, card: Idea | None
) -> bool:
    """Whether the model chose a town for a region by itself. A guess by the name, so it only
    advises. A route that it made up is told about in the status."""
    if changes.route or before.destination or card or had_a_choice(state):
        return False
    return bool(changes.destination) and not was_named(changes.destination, state["messages"])


def out_of_date(state: dict[str, Any], before: TripBrief, after: TripBrief) -> dict[str, Any]:
    """What stops being true after a change of the note, as an update of the state."""
    update: dict[str, Any] = {}
    if priced_part(before) != priced_part(after):
        update["ideas"] = with_old_prices(state)
    if searched_part(before) != searched_part(after):
        # Old offers answer an old question, so their numbers stop working.
        update |= {"found": {}, "chosen": False}
        if before.route == after.route:  # Choosing one of them does not make the others old.
            update["routes"] = {}
    return update | forget_tours(before, after)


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
    if advice := choose_first(runtime.state, brief):
        return answer(runtime, f"Not searched. {advice}")

    def report(text: str) -> None:
        runtime.stream_writer({"status": text})

    if brief.by_road and not brief.route:
        engine = runtime.context.engine
        report("Sprawdzam drogę autem i miasta po drodze")
        road, _ = await find_road(engine, brief)
        if advice := await sleep_on_the_way(engine, runtime.state, brief, road):
            return answer(runtime, advice)

    try:
        if brief.route:
            found = await find_route_offers(runtime.context.engine, brief, report)
        else:
            tour = await _tour_of(runtime, brief)
            found = await find_offers(runtime.context.engine, brief, report, tour)
    except (ProviderError, ValidationError) as error:
        return answer(runtime, f"Search failed: {error}")
    async with runtime.context.sessions() as session:
        offers = found.pool or found.flights
        search_id = await save_search(session, "agent", brief, offers, found.warnings)
    if not found.suggestions:
        text = "Nothing found. " + ("No stays." if found.flights else "No flights.")
        lines = [text, *found.warnings, *_nearby_lines(found)]
        return answer(runtime, "\n".join(lines), found={})
    offers = _numbered(found, {})
    saved = {
        "offers": offers,
        "latest": list(offers),
        "searches": [str(search_id)],
        "airbnb_url": found.airbnb_url,
        "warnings": found.warnings,
        "other_dates": [_nearby_line(f, found.flights) for f in found.nearby],
    }
    if found.road:
        saved["road"] = str(found.road.id)
    if found.hires:
        saved["hires"] = [str(hire.id) for hire in found.hires]
    if found.dates:
        saved["dates"] = [day.isoformat() for day in found.dates]
    return answer(runtime, _describe(found, _by_id(offers), brief), found=saved)


@tool
async def show_more(what: Literal["stays", "flights"], runtime: Runtime) -> Command:
    """Get offers that were not on any card yet, for the same trip. Call it whenever the user wants
    others than those shown, before you say anything about what is left. Takes up to 15 seconds.

    Args:
        what: stays for other hotels or flats, flights for other connections.
    """
    found = runtime.state.get("found") or {}
    if not found.get("offers"):
        return answer(runtime, "No current offers. Call search_offers first.")
    brief = _on_days(brief_of(runtime.state), found)
    if what == "flights" and brief.transport != "plane":
        return answer(runtime, "They do not fly on this trip.")
    tour = await _tour_of(runtime, brief)
    offers_seen = await _offers_of(runtime, found)
    cards = [Pair.of(variant, offers_seen) for variant in found.get("shown", [])]
    if not cards:
        return answer(runtime, "Nothing is on the cards yet. Call propose_trip.")
    async with runtime.context.sessions() as session:
        pool = await load_searches(session, map(uuid.UUID, found.get("searches", [])))
    if brief.route:
        pool = _others(what, pool, cards)
    found = dict(found)
    if what == "flights" and brief.rents_car:
        pool += await _more_hires(runtime, found, pool, cards, brief, tour)
    pairs = _not_shown(what, _pairs_of(pool, brief, tour), cards)
    everywhere = brief.route or found.get("wider") or brief.transport == "camper"
    if what == "stays" and not (everywhere or _enough(pairs, brief)):
        runtime.stream_writer({"status": "Szukam noclegów dalej od centrum"})
        nights = [(s.check_in, s.check_out) for s in min(cards, key=lambda p: p.total).stays]
        try:
            more = await find_more_stays(runtime.context.engine, brief, nights)
        except ProviderError as error:
            return answer(runtime, f"Search failed: {error}")
        async with runtime.context.sessions() as session:
            found["searches"] = [
                *found.get("searches", []),
                str(await save_search(session, "agent", brief, more, [])),
            ]
        found["wider"] = True
        pairs = _not_shown(what, _pairs_of([*pool, *more], brief, tour), cards)
    if not pairs:
        text = (
            f"The sources have no other {what} for this trip, also away from the centre. Say so, "
            "and suggest one change that can bring more: other dates, another airport or a "
            "lower rating."
        )
        return answer(runtime, text, found=found)
    fresh = shortlist(pairs, brief)
    fresh.rides = [o for o in pool if isinstance(o, RideOffer)]
    offers = _numbered(fresh, found["offers"])
    found |= {"offers": found["offers"] | offers, "latest": list(offers)}
    lines = [
        f"New {what}, none of them was on a card. Call propose_trip with these numbers.",
        _describe(fresh, _by_id(offers), brief),
        *_compared_with_cards(fresh, cards, brief),
    ]
    return answer(runtime, "\n".join(lines), found=found)


async def _more_hires(
    runtime: Runtime,
    found: dict[str, Any],
    pool: list[AnyOffer],
    cards: list[Pair],
    brief: TripBrief,
    tour: TourOffer | None,
) -> list[AnyOffer]:
    """Cars for the hours of the flights that were not on a card yet."""
    without = [o for o in pool if not isinstance(o, HireOffer)]
    fresh = _not_shown("flights", _pairs_of(without, brief, tour), cards)
    if not fresh:
        return []
    flights = shortlist(fresh, brief).flights
    hires, _ = await find_hires(runtime.context.engine, brief, flights)
    async with runtime.context.sessions() as session:
        search = await save_search(session, "agent", brief, hires, [])
    found["searches"] = [*found.get("searches", []), str(search)]
    found["hires"] = [*found.get("hires", []), *(str(hire.id) for hire in hires)]
    return list(hires)


def _numbered(found: Found, known: dict[str, str]) -> dict[str, str]:
    """Numbers for the offers the model reads. One that has a number keeps it."""
    old, numbers = _by_id(known), {}
    for letter, offers in (("F", found.flights), ("S", found.stays), ("X", found.rides)):
        count = sum(number.startswith(letter) for number in known)
        for offer in offers:
            number = old.get(str(offer.id))
            if number is None:
                count += 1
                number = f"{letter}{count}"
            numbers[number] = str(offer.id)
    return numbers


def _by_id(offers: dict[str, str]) -> dict[str, str]:
    return {offer_id: number for number, offer_id in offers.items()}


async def _offers_of(runtime: Runtime, found: dict[str, Any]) -> dict[uuid.UUID, AnyOffer]:
    """The offers with a number, and the tour of the trip."""
    ids = [*found["offers"].values()]
    ids += [v[key] for v in found.get("shown", []) for key in EXTRAS if v.get(key)]
    async with runtime.context.sessions() as session:
        return await load_offers(session, map(uuid.UUID, ids))


def _on_days(brief: TripBrief, found: dict[str, Any]) -> TripBrief:
    """The note with the days the route was searched for. The note itself may say only "in May"."""
    if not (brief.route and found.get("dates")):
        return brief
    start, end = map(date.fromisoformat, found["dates"])
    return brief.model_copy(update={"departure_date": start, "return_date": end, "flex_days": 0})


def _others(what: str, pool: list[AnyOffer], cards: list[Pair]) -> list[AnyOffer]:
    """Without the offers from the cards. A stop with nothing else keeps what it had."""
    if what == "flights":
        seen = {p.flight.flight_key for p in cards if p.flight}
        return [o for o in pool if not (isinstance(o, FlightOffer) and o.flight_key in seen)]
    shown = {(s.city, s.name) for p in cards for s in p.stays}
    stays = [o for o in pool if isinstance(o, StayOffer)]
    fresh = [s for s in stays if (s.city, s.name) not in shown]
    known = {(s.city, s.check_in, s.check_out) for s in fresh}
    kept = [s for s in stays if (s.city, s.check_in, s.check_out) not in known]
    return [o for o in pool if not isinstance(o, StayOffer)] + fresh + kept


def _pairs_of(offers: list[AnyOffer], brief: TripBrief, tour: TourOffer | None) -> list[Pair]:
    flights = [o for o in offers if isinstance(o, FlightOffer)]
    stays = [o for o in offers if isinstance(o, StayOffer)]
    road = next((o for o in offers if isinstance(o, RoadOffer)), None)
    hires = [o for o in offers if isinstance(o, HireOffer)]
    if brief.route:
        rides = [o for o in offers if isinstance(o, RideOffer)]
        return with_hire(with_road(route_pairs(flights, stays, rides, brief), road), hires)
    return with_hire(pair_up(flights, stays, brief, tour, road), hires)


def _not_shown(what: str, pairs: list[Pair], cards: list[Pair]) -> list[Pair]:
    if what == "flights":
        seen = {p.flight.flight_key for p in cards if p.flight}
        return [p for p in pairs if p.flight and p.flight.flight_key not in seen]
    hotels = {stay.name for p in cards for stay in p.stays}
    # With a tour there are two stays, and one new is already something else.
    return [p for p in pairs if not {stay.name for stay in p.stays} <= hotels]


def _enough(pairs: list[Pair], brief: TripBrief) -> bool:
    budget = brief.total_budget()
    good = [p for p in pairs if has_good_stay(p) and (budget is None or p.total <= budget)]
    return len({p.stay.name for p in good}) >= ENOUGH_HOTELS


def _compared_with_cards(fresh: Found, cards: list[Pair], brief: TripBrief) -> list[str]:
    """What the new ones cost and give next to the best card so far, so the answer to "others?"
    is never just "no"."""
    best = max(cards, key=lambda p: p.total)
    lines = [f"Next to the dearest card so far, {best.total} PLN:"]
    for kind, pair in fresh.suggestions.items():
        difference = pair.total - best.total
        cost = f"{abs(difference)} PLN {'more' if difference >= 0 else 'less'}"
        better = ", ".join(gains(pair, best)) or "nothing the code can name"
        lines.append(f"{kind}: {cost}, and it is better in: {better}")
    budget = brief.total_budget()
    if budget and all(p.total > budget for p in fresh.suggestions.values()):
        lines.append(
            "All new ones are over the budget. Say how much more they cost and what that buys, "
            "and ask if they want to add it."
        )
    return lines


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
    brief = _on_days(brief_of(runtime.state), found)
    tour = await _tour_of(runtime, brief)
    async with runtime.context.sessions() as session:
        hired = found.get("hires") or []
        ids = [*numbers.values(), *([found["road"]] if found.get("road") else []), *hired]
        by_id = await load_offers(session, map(uuid.UUID, ids))
        hires = [by_id[uuid.UUID(i)] for i in hired]
        road = by_id[uuid.UUID(found["road"])] if found.get("road") else None
        offers = {number: by_id[uuid.UUID(i)] for number, i in numbers.items()}
        # After show_more only the new offers count, unless the user goes back to an old one.
        latest = found.get("latest") or list(numbers)
        wanted = {
            n
            for c in (sensible, comfortable)
            if c
            for n in (c.flight, c.stay, c.second_stay, *(c.stays or []), *(c.rides or []))
        }
        compared = latest if wanted <= {*latest, None} else list(numbers)
        allowed = [offers[number] for number in compared if number not in (exclude or [])]
        pairs = _pairs_of([*allowed, *([road] if road else []), *hires], brief, tour)
        if not pairs:
            return answer(runtime, "Nothing is left after these exclusions. Search again.")
        cheapest = min(pairs, key=lambda p: p.likely_total)
        variants = [_variant("cheapest", cheapest, cheapest_why)]
        taken = [cheapest]
        budget_notes = [_budget_note("cheapest", cheapest, brief)]
        for kind, choice in (("sensible", sensible), ("comfortable", comfortable)):
            if choice is None:
                continue
            try:
                best = best_for(kind, pairs, taken, brief)
                if brief.route:
                    pair = _route_pair(kind, choice, offers, brief, best)
                else:
                    pair = _pair(choice, offers, brief, tour)
                priced = with_hire(with_road([pair], road), hires)
                if not priced:
                    raise ValueError(f"no car can be hired for the hours of {choice.flight}")
                [pair] = priced
                _check_standard(kind, pair, best, offers, brief)
            except ValueError as error:
                return answer(runtime, f"Not shown. {kind}: {error}")
            variant = _variant(kind, pair, choice.why)
            if any(_same_offers(variant, shown) for shown in variants) or any(
                repeats(pair, other) for other in taken
            ):
                text = "Choose another stay" + ("." if best else ", or null: two cards are fine.")
                return answer(
                    runtime,
                    f"Not shown. {kind} is the hotel of another card without a better flight. "
                    f"{text}",
                )
            variants.append(variant)
            taken.append(pair)
            budget_notes.append(_budget_note(kind, pair, brief))
            budget_notes.append(_extra_note(kind, pair, cheapest))
        proposal = Proposal(
            id=uuid.uuid4(),
            conversation_id=runtime.context.conversation_id,
            brief=brief_of(runtime.state).model_dump(mode="json"),
            variants=variants,
            airbnb_url=found.get("airbnb_url"),
            warnings=[*found.get("warnings", []), *_about_earlier(found, cheapest)],
        )
        session.add(proposal)
        await session.commit()
    text = " ".join(["The cards are on the screen.", *filter(None, budget_notes)])
    text += "\nWhat is on them. Say nothing else about these flights and stays:\n"
    people = (brief.adults or 1) + len(brief.children_ages)
    cards = zip(variants, taken, strict=True)
    text += "\n".join(_card_line(v["kind"], pair, people) for v, pair in cards)
    if other_time := better_time(runtime.state):
        # Nearby days save less, and with both the model forgot the bigger change on the screen.
        text += (
            f"\nThe cheaper changes from find_savings are on the screen too. Of the dates speak "
            f"first about {other_time}"
        )
    elif other_dates := found.get("other_dates"):
        text += "\nCheaper on other dates. Tell the user and ask if the trip can move:\n"
        text += "\n".join(other_dates)
    budget = brief.total_budget()
    if budget and cheapest.total > budget and not brief.tour:
        if hint := savings_hint(runtime.state, [places_of(brief)]):
            text += f"\n{hint}"
    # Cards for the same search add up, so that show_more knows what the user has seen.
    found = found | {"shown": [*found.get("shown", []), *variants]}
    found["lowest"] = str(min(cheapest.total, Decimal(found.get("lowest", cheapest.total))))
    return answer(runtime, text, artifact={"proposal_id": str(proposal.id)}, found=found)


def _about_earlier(found: dict[str, Any], cheapest: Pair) -> list[str]:
    """The next cards are the cheapest of what is left, and their name must not mislead."""
    lowest = Decimal(found.get("lowest", cheapest.total))
    if cheapest.total <= lowest:
        return []
    return [
        f"To kolejne propozycje. Najtańsza podróż z wcześniejszych kart kosztuje {lowest:.0f} zł"
    ]


TOOLS = [
    update_trip_brief,
    *IDEA_TOOLS,
    *ROUTE_TOOLS,
    search_offers,
    propose_trip,
    show_more,
    *SAVINGS_TOOLS,
    remember,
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
    if brief.transport != "plane":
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


def _route_pair(
    kind: str,
    choice: Choice,
    offers: dict[str, AnyOffer],
    brief: TripBrief,
    best: Pair | None,
) -> Pair:
    """The parts the model named, and for the others those of the best pair of this kind."""
    if best is None:
        raise ValueError("nothing is left for this variant. Send null")
    flight = best.flight
    if choice.flight and flight:
        flight = offers.get(choice.flight)
        if not isinstance(flight, FlightOffer):
            raise ValueError(f"there is no flight {choice.flight} in the latest results")
        if flight.tiring:
            raise ValueError(f"{choice.flight} is TIRING, so it can only be the cheapest variant")
    rides = list(best.rides)
    if choice.rides:
        rides = [offers.get(number) for number in choice.rides]
        wanted = list(zip(brief.route, brief.route[1:], strict=False))
        if [(r.start, r.end) if isinstance(r, RideOffer) else None for r in rides] != [
            (a.city, b.city) for a, b in wanted
        ]:
            moves = ", ".join(f"{a.city} to {b.city}" for a, b in wanted)
            raise ValueError(f"give one ride for each move, in order: {moves}")
    landing = flight.dates[0] if flight else brief.departure_date
    nights = nights_of(brief.route, brief.departure_date, landing, rides)
    if nights is None:
        raise ValueError("a night on the way leaves no night at one of the stops")
    needed = [(stop.city, *dates) for stop, dates in zip(brief.route, nights, strict=True)]
    stays = [offers.get(number) for number in choice.stays or []] or list(best.stays)
    if [(s.city, s.check_in, s.check_out) if isinstance(s, StayOffer) else None for s in stays] != (
        needed
    ):
        lines = [
            f"{city} {first} to {last}: "
            + ", ".join(
                n
                for n, o in offers.items()
                if isinstance(o, StayOffer)
                and (o.city, o.check_in, o.check_out) == (city, first, last)
            )
            for city, first, last in needed
        ]
        raise ValueError(f"give one stay for each stop. {'; '.join(lines)}")
    return Pair(flight, stays[0], more=tuple(stays[1:]), rides=tuple(rides))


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
    if brief.transport != "plane":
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
    if sum(s.stopover for s in pair.stays) > sum(s.stopover for s in best.stays):
        weaker, lacks = True, [*lacks, "full campsites with showers"]
    if weaker and not _is_too_dear(best, pair, brief):
        numbers = {offer.id: number for number, offer in offers.items()}
        ids = " + ".join(numbers[o.id] for o in (best.flight, *best.stays) if o)
        raise ValueError(
            f"{ids} for {best.total} PLN is better, because this one lacks: {', '.join(lacks)}. "
            "Use it, or put its number in exclude if the user ruled it out"
        )


def _is_too_dear(best: Pair, pair: Pair, brief: TripBrief) -> bool:
    """Whether the budget is a good reason to take the weaker pair. A stay that is not good needs a
    sum close to the budget for that, because nothing else makes up for it."""
    budget = brief.total_budget()
    if budget is None or best.total <= budget or pair.total >= best.total:
        return False
    return has_good_stay(pair) or fits_budget(pair, budget)


async def _read_places(engine: SearchEngine, before: TripBrief, after: TripBrief) -> list[str]:
    """Catches an island or a wrong country before the search, while it is easy to ask."""
    lines = []
    known = {before.destination, *before.origins}
    known |= {stop.city for stop in before.route}
    stops = [stop.city for stop in after.route]
    for name in filter(None, dict.fromkeys([after.destination, *stops, *after.origins])):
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


def _card_line(kind: str, pair: Pair, people: int) -> str:
    """The model once praised a direct flight of an offer that was not on the card."""
    parts = [_flight_line(pair.flight)] if pair.flight else []
    parts += [_stay_line(pair.stay)]
    for ride, stay in zip(pair.rides, pair.more, strict=True):
        parts += [_ride_line(ride), f"{stay.city}: {_stay_line(stay)}"]
    parts += [_stay_line(pair.after)] if pair.after else []
    line = f"{kind}: {' + '.join(parts)}"
    if pair.road:
        what = f"the way by {pair.road.vehicle}" if pair.road.from_home else "fuel and tolls"
        line += f" + {what} {pair.road.total_price:.0f} PLN"
    if pair.hire:
        line += f" + {_hire_line(pair.hire)}"
    warned = cautions(pair, people)
    return f"{line} | the card warns: {'; '.join(warned) or 'about nothing'}"


def _variant(kind: str, pair: Pair, why: str) -> dict[str, Any]:
    dates = [day.isoformat() for day in pair.note_dates]
    return {"kind": kind, **pair.ids, "why": why, "dates": dates}


def _budget_note(kind: str, pair: Pair, brief: TripBrief) -> str | None:
    budget = brief.total_budget()
    if budget is None:
        return None
    left = budget - pair.total
    by_car = brief.by_road and not pair.road
    note = f"{kind}: {'within' if left >= 0 else 'OVER'} budget by {abs(left)} PLN"
    if pair.unpriced:
        rides = ", ".join(f"{r.mode} {r.start} to {r.end}" for r in pair.unpriced)
        note += f", but WITHOUT the price of: {rides}. Say that this comes on top"
    elif by_car:
        note += ", but WITHOUT the fuel and the tolls. Say that they come on top"
    elif brief.rents_car:
        left_out = [
            *(["the hire of a car"] if not pair.hire else []),
            *(["the fuel"] if not pair.road else []),
        ]
        if left_out:
            note += f", but WITHOUT {' and '.join(left_out)}. Say so"
    return f"{note}."


def _extra_note(kind: str, pair: Pair, cheapest: Pair) -> str:
    better = ", ".join(gains(pair, cheapest)) or "nothing the code can name"
    if not same_unpriced(pair, cheapest):
        return f"{kind} gives more than cheapest: {better}. The prices cannot be compared."
    return f"{kind} costs {pair.total - cheapest.total} PLN more than cheapest and gives: {better}."


def _same_offers(one: dict[str, Any], other: dict[str, Any]) -> bool:
    return all(one.get(key) == other.get(key) for key in (*OFFER_KEYS, *LISTS))


def _describe(found: Found, numbers: dict[str, str], brief: TripBrief) -> str:
    return (describe_route if brief.route else describe)(found, numbers, brief)


def describe_route(found: Found, numbers: dict[str, str], brief: TripBrief) -> str:
    """The parts of a route in the order of travelling, for the model."""
    trip = brief.model_copy(
        update=dict(zip(("departure_date", "return_date"), found.dates or (), strict=False))
    )
    lines = ["A variant is one flight, one stay at every stop and one ride for every move."]
    if found.dates and brief.flex_days:
        days = f"{found.dates[0]} to {found.dates[1]}"
        lines.append(
            f"The cheapest days for the flights: {days}."
            if brief.transport == "plane"
            else f"The prices are for {days}, the middle of the time they named. Nobody compared "
            "other days, so name these and ask if they suit them."
        )
    if brief.transport == "plane":
        lines += ["== Flights there and home =="]
        lines += [f"{numbers[str(f.id)]} | {_flight_line(f)}" for f in found.flights]
    lines += _road_lines(found.road, brief)
    lines += _hire_lines(found, numbers)
    late = [f for f in found.flights if f.dates[0] > trip.departure_date]
    if late:
        first = trip.route[0]
        lines.append(
            f"{', '.join(numbers[str(f.id)] for f in late)}: landing on a later day, so fewer than "
            f"{first.nights} nights are left in {first.city}. Tell the user when a variant has it."
        )
    days = [*ride_days(trip.route, trip.departure_date), None]
    for index, stop in enumerate(trip.route):
        lines.append(f"== Stays in {stop.city} ==")
        here = [s for s in found.stays if s.city == stop.city]
        lines += [
            f"{numbers[str(s.id)]} | {s.check_in} to {s.check_out} | {_stay_line(s)}" for s in here
        ]
        if (day := days[index]) is None:
            break
        after = trip.route[index + 1]
        rides = [r for r in found.rides if (r.start, r.end, r.day) == (stop.city, after.city, day)]
        lines.append(f"== {stop.city} to {after.city} on {day} ==")
        agreed = {r.id for r in usable_rides(rides, after, trip)}
        lines += [f"{numbers[str(r.id)]} | {_ride_line(r)}" for r in rides if r.id in agreed] or [
            "No ride found"
        ]
    lines += _suggested_lines(found, numbers, brief)
    lines += _school_lines(found, brief)
    lines += [f"Warning: {w}" for w in found.warnings]
    return "\n".join(lines)


def describe(found: Found, numbers: dict[str, str], brief: TripBrief) -> str:
    """A short list for the model instead of the long raw answers from the sources."""
    flights = {numbers[str(f.id)]: f for f in found.flights}
    stays = {numbers[str(s.id)]: s for s in found.stays}
    lines = ["A flight and a stay fit together only within one block of dates."]
    if brief.transport != "plane":
        lines = ["They do not fly, so a variant is a stay alone."]
    if brief.tour:
        lines = [
            f"The tour {brief.tour.name} takes {brief.tour.days} days, so a variant has two stays: "
            "stay until it starts and second_stay from the day it ends. The sums include the tour.",
            *(
                f"{n} | {f.dates[0]} to {f.dates[1]} | {_flight_line(f)}"
                for n, f in flights.items()
            ),
        ]
    lines += _road_lines(found.road, brief)
    lines += _hire_lines(found, numbers)
    for dates in dict.fromkeys((s.check_in, s.check_out) for s in found.stays):
        lines.append(f"== {dates[0]} to {dates[1]} ==")
        if not brief.tour:
            lines += [f"{n} | {_flight_line(f)}" for n, f in flights.items() if f.dates == dates]
        lines += [
            f"{n} | {_stay_line(s)}" for n, s in stays.items() if (s.check_in, s.check_out) == dates
        ]
    lines += _notable_lines(found, numbers)
    lines += _dates_compared(found)
    lines += _suggested_lines(found, numbers, brief)
    lines += _school_lines(found, brief)
    lines += [f"Warning: {w}" for w in found.warnings]
    lines += _nearby_lines(found)
    return "\n".join(lines)


def _school_lines(found: Found, brief: TripBrief) -> list[str]:
    """The code looks for the cheapest days, and those are often in school time."""
    lines = []
    for first, last in dict.fromkeys(pair.note_dates for pair in found.suggestions.values()):
        if lost := lessons_lost(first, last, brief.children_ages):
            line = f"{first} to {last} is SCHOOL TIME: about {lost} days of lessons lost"
            if may_be_winter_break(first, last):
                line += ", unless it is the winter break of their region"
            lines.append(f"{line}. Say it once.")
    return lines


def _road_lines(road: RoadOffer | None, brief: TripBrief) -> list[str]:
    """The way by car, for the model. It is the same in every variant."""
    if road is None:
        return []
    fees = ", ".join(f"{_plain(fee.name)} {fee.total_price:.0f}" for fee in road.fees)
    lines = [
        "== The way by car, already in the sum of every variant ==",
        *(
            f"{leg.day}: {leg.start} to {leg.end}, {leg.km} km, "
            f"{leg.minutes // 60}h{leg.minutes % 60:02} of driving"
            for leg in road.legs
        ),
        f"Fuel {road.fuel_price:.0f} PLN: {road.litres} l of {road.fuel}, "
        f"{road.consumption:g} l for 100 km. Tolls {road.fees_price:.0f} PLN: {fees or 'none'}",
    ]
    if road.vehicle == "camper":
        lines += _camper_lines(road, brief)
    elif road.from_home and brief.car is None:
        lines.append(
            "Nobody said what the car burns, so this is an average one with petrol. Say it and ask "
            "what theirs is."
        )
    if road.fees_missing:
        where = f" in {', '.join(road.unchecked)}" if road.unchecked else ""
        lines.append(f"Some tolls or ferries{where} are NOT known, so not in the sum. Say so.")
    longest = max(leg.minutes for leg in road.legs)
    if longest > LONG_DAY and (brief.route or nights_on_the_way(brief, longest)):
        lines.append(
            "A day with more than 9 hours of driving is too much. Offer a route with a night in a "
            "town on the way, there and back, and name it."
        )
    elif longest > LONG_DAY:
        lines.append(
            "A day with more than 9 hours of driving is too much, and the trip is too short for "
            "nights on the way. Say so, and offer more days or a flight."
        )
    return lines


def _camper_lines(road: RoadOffer, brief: TripBrief) -> list[str]:
    lines = ["The times are those of a car, and a camper needs more. Say it once."]
    if road.hire_price is not None:
        what = (
            "an ESTIMATE from Polish price lists" if road.hire_estimated else "the price they gave"
        )
        lines.append(
            f"Hire of the camper {road.hire_price:.0f} PLN for {road.hire_days} days: {what}"
        )
    if road.hire_estimated:
        lines.append(
            "Nobody publishes live prices of campers. Call it an estimate and ask for the price of "
            "a day when they have an offer."
        )
    if brief.camper_or_usual.consumption is None:
        lines.append("Nobody said what it burns, so this is a usual one.")
    lines.append(
        "The prices of the campsites are estimates from the average of the country, the season, "
        "the stars and the kind of the place. A STOPOVER is a place for the night without "
        "showers. They have to book and check the season themselves."
    )
    return lines


def _hire_lines(found: Found, numbers: dict[str, str]) -> list[str]:
    """The hired cars, for the model. The hours of the flight decide which one."""
    if not found.hires:
        return []
    lines = ["== A hired car, already in the sum of every variant with these flights =="]
    for hire in found.hires:
        flights = [numbers[str(f.id)] for f in found.flights if hire_for(f, [hire])]
        line = _hire_line(hire)
        if hire.others:
            others = (f"{o.category} {o.name} {o.total_price:.0f} PLN" for o in hire.others)
            line += f" | others behind the link: {', '.join(others)}"
        lines.append(f"{', '.join(flights) or 'other flights'} | {line}")
    lines.append(
        "The driver needs a credit card for the deposit. The fuel "
        f"{'between the stops is counted, for trips around it' if found.road else 'there'} comes "
        "on top. Say both once."
    )
    return lines


def _hire_line(hire: HireOffer) -> str:
    gears = "automatic" if hire.automatic else "manual"
    line = (
        f"hired car {hire.total_price:.0f} PLN for {hire.days} days: {_plain(hire.name)} or "
        f"similar, {hire.category}, {gears}, {hire.seats} seats, {_plain(hire.seller)}, "
        f"{hire.pickup_place}"
    )
    if hire.dropoff != hire.pickup:
        line += f", given back at {hire.dropoff_place}"
    if hire.electric:
        line += ", ELECTRIC, charging not counted"
    if not hire.unlimited_km:
        line += ", with a LIMIT of kilometres that the source does not tell"
    if hire.rating:
        line += f", company rated {hire.rating}/10"
    if hire.deposit:
        line += f", deposit {hire.deposit:.0f} PLN"
    return line


def _suggested_lines(found: Found, numbers: dict[str, str], brief: TripBrief) -> list[str]:
    lines = ["== Suggested pairs =="]
    for kind, pair in found.suggestions.items():
        ids = [str(o.id) for o in (pair.flight, *pair.stays, *pair.rides) if o]
        line = f"{kind}: {' + '.join(numbers[i] for i in ids)} = {pair.total} PLN"
        if note := _budget_note(kind, pair, brief):
            line += f" ({note})"
        for other in found.suggestions.values():
            if other is pair:
                break
            if [s.name for s in other.stays] == [s.name for s in pair.stays]:
                better = ", ".join(flight_gains(pair, other))
                line += f" The same stay again, so say in why what is better: {better}."
        lines.append(line)
    return lines


def _notable_lines(found: Found, numbers: dict[str, str]) -> list[str]:
    if not found.notable:
        return []
    cheapest = min(f.total_price for f in found.flights)
    kinds: dict[str, list[str]] = {}
    for what, flight in found.notable.items():
        kinds.setdefault(str(flight.id), []).append(what)
    prices = {str(f.id): f.total_price for f in found.notable.values()}
    lines = ["== Flights worth a few words, also when no card has them =="]
    for flight_id, what in kinds.items():
        extra = prices[flight_id] - cheapest
        lines.append(
            f"{numbers[flight_id]}: the cheapest {' and '.join(what)}, {extra} PLN more than the "
            "cheapest flight"
        )
    return lines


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
    return lines + [_nearby_line(f, found.flights) for f in found.nearby]


def _nearby_line(flight: FlightOffer, others: list[FlightOffer]) -> str:
    """The saving is counted here: the model once called the whole price a saving."""
    line = f"{flight.dates[0]} to {flight.dates[1]} | {_flight_line(flight)}"
    if not others:
        return line
    cheapest = min(others, key=lambda f: f.total_price)
    saved = cheapest.total_price - flight.total_price
    nights, usual = ((f.dates[1] - f.dates[0]).days for f in (flight, cheapest))
    length = f", but {nights} nights instead of {usual}" if nights != usual else ""
    if saved <= 0:  # Everything on their dates is tiring, so a dearer one is still worth a word.
        return f"{-saved:.0f} PLN MORE{length}, but not tiring | {line}"
    return f"SAVES {saved:.0f} PLN{length} | {line}"


def _flight_line(offer: FlightOffer) -> str:
    legs = " / ".join(_leg(leg) for leg in (offer.outbound, offer.inbound) if leg)
    carriers = ", ".join(sorted({s.carrier for s in [*offer.outbound, *offer.inbound]}))
    waits = [_wait(w) for w in [*offer.outbound_waits, *offer.inbound_waits]]
    kind = "direct" if is_direct(offer) else "; ".join(waits)
    line = f"{offer.total_price} PLN | {legs} | {kind} | {_plain(carriers)}"
    if returns_elsewhere(offer):
        line += f" | HOME TO ANOTHER AIRPORT: {offer.inbound[-1].to_airport}"
    return line


def _ride_line(ride: RideOffer) -> str:
    hours = f"{ride.minutes // 60}h{ride.minutes % 60:02} door to door"
    when = ""
    if ride.departure and ride.arrival:
        when = f"{ride.departure:%m-%d %H:%M} to {ride.arrival:%m-%d %H:%M}"
    parts = [
        "in the sum of the way by car"
        if ride.in_road
        else f"{ride.total_price} PLN"
        if ride.price_known
        else "PRICE UNKNOWN, on the page of the seller",
        f"{ride.mode} {ride.start} to {ride.end}",
        hours,
        when,
        "NIGHT ON BOARD" if ride.nights else "",
        _plain(ride.seller),
    ]
    return " | ".join(filter(None, parts))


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
        "price ESTIMATED" if offer.price_estimated else None,
        f"rating {offer.rating} ({offer.reviews or 0} reviews)" if offer.rating else "no rating",
        f"{offer.stars} stars" if offer.stars else None,
        "SHARED FLAT OR HOSTEL"
        if is_shared(offer)
        else "STOPOVER for campers"
        if offer.stopover
        else offer.stay_type,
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
