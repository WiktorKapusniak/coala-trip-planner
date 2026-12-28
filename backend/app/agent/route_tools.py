"""Ideas for a trip through several places: the model proposes, the code prices and compares."""

import asyncio
from datetime import UTC, date, datetime
from decimal import Decimal
from itertools import pairwise
from typing import Annotated, Any

from langchain.tools import tool
from langgraph.types import Command
from pydantic import BaseModel, Field

from app.agent.context import Runtime, answer
from app.agent.explorer import RATING, typical
from app.agent.hire import find_hires
from app.agent.period import When
from app.agent.route import TOO_LONG_DAY, nights_of, pick_rides, shorter_order, total_nights
from app.agent.route_finder import dates_from, find_way, route_flights
from app.agent.settled import QUESTIONS, longest_drive, nights_on_the_way, towns_between
from app.agent.state import BriefChanges, Stop, TripBrief, brief_of, savings_hint
from app.search.engine import SearchEngine
from app.search.places import plain
from app.search.providers.base import PlaceError, ProviderError
from app.search.schemas import FlightOffer, RideMode, RideOffer, RoadLeg, RoadOffer, StayOffer

# One slow idea must not hold back the others.
PATIENCE = 45
# Going the other way round has to save something to be worth a change.
WORTH_TURNING = Decimal("0.95")


class IdeaStop(BaseModel):
    city: str = Field(
        max_length=60, description="A town, not a park or a lake. In English, such as Bergen"
    )
    country: str = Field(max_length=60, description="In English")
    nights: int = Field(ge=1, le=30)
    see: str = Field(
        max_length=160,
        description="In the user's language: the two or three things really worth seeing there, by "
        "name, also those a short trip away",
    )
    by: RideMode | None = Field(
        None,
        description="How to get there from the stop before, only when the user wants it or the "
        "ride itself is worth it, such as the train from Oslo to Bergen",
    )


class RouteIdea(BaseModel):
    name: str = Field(max_length=60, description="In the user's language: Stolice i fiordy")
    why: str = Field(
        max_length=200,
        description="One sentence for the user: what is special in this route. Nothing about price",
    )
    stops: list[IdeaStop] = Field(min_length=2, max_length=8)


class RouteStop(BaseModel):
    city: str  # Polish, such as "Bergen, Norwegia"
    nights: int
    see: str
    by: RideMode | None = None
    # How many are left there after a night on the way, when it is fewer than planned.
    nights_there: int | None = None


class RouteRide(BaseModel):
    mode: RideMode
    minutes: int
    seller: str
    # None when nobody knows the price. The total does not include it then.
    price: Decimal | None
    # In their own or hired car: the price is in road_price of the card.
    in_road: bool = False


class RouteCard(BaseModel):
    """One route with a rough cost for the whole group."""

    number: str
    name: str
    why: str
    stops: list[RouteStop]
    rides: list[RouteRide]
    departure: date
    back: date
    from_airport: str | None = None
    lands_at: str | None = None
    leaves_from: str | None = None
    flight_price: Decimal | None = None
    # The whole way by car: the fuel and the tolls. Only with their own one from home and back.
    road_price: Decimal | None = None
    road_km: int | None = None
    way_there: RoadLeg | None = None
    way_home: RoadLeg | None = None
    # A car hired there, or the camper that takes them from home.
    hire_price: Decimal | None = None
    camper: bool = False
    # They want a car, and nobody knows its price, so it is not in the total.
    hire_missing: bool = False
    stay_price: Decimal
    total_price: Decimal
    over_budget: bool
    checked_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class TooFar(ValueError):
    """A drive of the route is too long for one day."""

    def __init__(self, far: list[RoadLeg], road: RoadOffer, trip: TripBrief) -> None:
        self.road, self.trip = road, trip
        self.nights = nights_on_the_way(trip, longest_drive(road).minutes, len(far))
        advice = (
            "Add a night in a town on the way, there and back. When there are such towns already, "
            "take others, nearer the middle of that drive, and do not take nights from the "
            "destination"
            if self.nights
            else "The trip is too short for nights on the way, so say it and offer more days, a "
            "nearer place or a flight"
        )
        drives = "; ".join(f"{d.start} to {d.end} is {_hours(d)} of driving" for d in far)
        super().__init__(f"{drives}, too much for one day. {advice}")


@tool
async def propose_routes(
    routes: Annotated[list[RouteIdea], Field(min_length=1, max_length=3)],
    runtime: Runtime,
    when: When | None = None,
    long_drives: bool = False,
    starts_in: str | None = None,
    ends_in: str | None = None,
    keep_order: bool = False,
) -> Command:
    """Price up to three routes through several places and show them as cards. Takes 20-40 s.

    The code finds the flight to the first stop and home from the last one, the rides between them
    and typical stays, and says when the other direction is cheaper. With their own
    car or a camper it counts the whole way from home and back, so the stops should make a loop.
    With a hired car it adds the hire, the fuel and the tolls between the stops. Such a route has \
to start and end in the same town, one with an airport.

    Args:
        routes: Two or three that really differ: other places, another pace or another way to \
travel. One is enough only when the user named the places or changes a route they have seen. Their \
nights have to fit the trip note.
        when: Only if the note has no time at all: a likely one.
        long_drives: true when the user wants to drive more than 10 hours a day, or when a route \
with nights on the way has come back once already. Its card then has a warning.
        starts_in: The stop where the user said they want to land or begin, spelled as in the \
stops. Never their home. Empty when they did not say it.
        ends_in: The stop the user said they want to go home from: Barcelona in "do Wenecji, a \
powrót z Barcelony". Empty when they did not say it.
        keep_order: true only when the user said the order of two or more stops, or asked to keep \
or reverse the order of a route they have seen. Never for the order you chose yourself.
    """
    brief = brief_of(runtime.state)
    if brief.needs_home and not brief.origins:
        return answer(runtime, "Not checked. Ask which city they can start from.")

    def report(text: str) -> None:
        runtime.stream_writer({"status": text})

    by_car = brief.by_road
    report(f"Sprawdzam trasy: {'drogę autem' if by_car else 'loty, przejazdy'} i noclegi")
    engine = runtime.context.engine
    ends = starts_in, ends_in
    answers = await asyncio.gather(
        *(
            asyncio.wait_for(
                _price(engine, brief, idea, when, long_drives, ends, keep_order), PATIENCE
            )
            for idea in routes
        ),
        return_exceptions=True,
    )
    known = dict(runtime.state.get("routes") or {})
    cards, lines, shown = [], [], []
    for idea, found in zip(routes, answers, strict=True):
        if isinstance(found, ProviderError | ValueError | TimeoutError):
            reason = str(found) or "the sources did not answer in time"
            lines.append(f"NOT SHOWN {idea.name}: {reason}")
            continue
        if isinstance(found, BaseException):
            raise found
        card, notes = found
        places = [(stop.city, stop.nights) for stop in card.stops]
        if same := next((c for c in shown if c[1] == places), None):
            lines.append(f"NOT SHOWN {idea.name}: in a good order it is the same as {same[0]}")
            continue
        shown.append((idea.name, places))
        card.number = f"R{len(known) + 1}"
        known[card.number] = card.model_dump(mode="json")
        cards.append(known[card.number])
        lines += [_line(card, brief), *notes]
    # Only for one of them, because OpenVan allows 30 questions in a minute.
    if far := next((a for a in answers if isinstance(a, TooFar) and a.nights), None):
        towns = await towns_between(engine, far.trip, far.road, far.nights, QUESTIONS // 2)
        start = longest_drive(far.road).start
        lines += [f"Checked towns for the drive from {start}: {line}" for line in towns]
    if not cards:
        short = all(isinstance(found, TooFar) and not found.nights for found in answers)
        advice = "" if short else "Correct it."
        silent = [
            isinstance(found, ProviderError | TimeoutError) and not isinstance(found, PlaceError)
            for found in answers
        ]
        if all(silent):
            advice = (
                "The sources of prices do not answer, so other routes will not help now. Say so "
                "and offer to try again in a few minutes. Do NOT say that there are no flights."
            )
        return answer(runtime, "\n".join(["Nothing on the screen.", *lines, advice]).strip())
    people = (brief.adults or 2) + len(brief.children_ages)
    if all(card["over_budget"] for card in cards):
        shown_places = [[stop["city"] for stop in card["stops"]] for card in cards]
        lines.append(
            savings_hint(runtime.state, shown_places, cards[0]["number"])
            or "Every route is over the budget. Say so first, and name one change that would "
            "really lower the cost, such as a nearer region."
        )
    if brief.adults is None:
        lines.append("Two people are assumed. Ask how many will go.")
    lines.append(
        "The routes are on the screen with rough prices, so write no amounts. Say in two or three "
        "sentences how the routes differ and which one you would take, and ask which one they "
        "choose."
        if len(cards) > 1
        else "One route is on the screen, with a rough price and its own button, so write no "
        "amounts. Say in two sentences what is good in it and ask what to change if it does not "
        "suit them. The ready answers are two or three real changes."
    )
    screen = {"routes": {"people": people, "cards": cards}}
    return answer(runtime, "\n".join(lines), artifact=screen, routes=known)


async def _price(
    engine: SearchEngine,
    brief: TripBrief,
    idea: RouteIdea,
    when: When | None,
    long_drives: bool = False,
    ends: tuple[str | None, str | None] = (None, None),
    keep_order: bool = False,
) -> tuple[RouteCard, list[str]]:
    """The card and what the model should know about it. Raises ValueError when it cannot be."""
    names = await asyncio.gather(*(engine.polish_name(s.city, s.country) for s in idea.stops))
    if gone := [name for name in names if brief.has_rejected(name)]:
        raise ValueError(f"the user has already rejected {', '.join(gone)}")
    stops = [
        RouteStop(city=name, **stop.model_dump(exclude={"city", "country"}))
        for name, stop in zip(names, idea.stops, strict=True)
    ]
    first, last, notes = _wanted_ends(idea, stops, ends)
    asked = keep_order or first is not None or last is not None
    wanted = [None if at is None else stops[at].city for at in (first, last)]
    if not keep_order:
        home = brief.origins[0] if brief.by_road else None
        stops, changed = await _in_order(engine, stops, home, first, last)
        notes += changed
    for city, stop, verb in zip(wanted, (stops[0], stops[-1]), ("start", "end"), strict=True):
        if city and stop.city != city:
            raise ValueError(f"the user wants it to {verb} in {city}")
    trip = _trip(brief, stops, when)
    flights: list[FlightOffer] = []
    if trip.transport == "plane":
        flights, trip, hint_back = await _best_way(engine, trip, asked)
        notes += hint_back
        if not flights:
            hint = (
                ". With a hired car the route can end in the town where it starts, so that they "
                "drive back for the flight home"
                if trip.rents_car and stops[0].city != stops[-1].city
                else ""
            )
            raise ValueError(f"no flights to the first stop or home from the last one then{hint}")
        if trip.route[0].city != stops[0].city:
            stops = stops[::-1]
    road, legs, silent = await find_way(engine, trip, quick=True)
    if not all(legs):
        raise ValueError("no way to travel between two of the stops")
    # Before the prices of the stays, so that a route to correct does not take their time.
    if road and not long_drives and (far := [d for d in road.legs if d.minutes > TOO_LONG_DAY]):
        raise TooFar(far, road, trip)
    rides = pick_rides("sensible", legs, trip)
    flight = flights[0] if flights else None
    landing = flight.dates[0] if flight else trip.departure_date
    nights = nights_of(trip.route, trip.departure_date, landing, rides)
    if nights is None:
        raise ValueError("a night on the way leaves no night at one of the stops: give it more")
    (hires, no_car), *stays = await asyncio.gather(
        find_hires(engine, trip, flights[:1]),
        *(_stay(engine, trip, s.city, *dates) for s, dates in zip(stops, nights, strict=True)),
    )
    hire = hires[0] if hires else None
    hire_price = hire.total_price if hire else road.hire_price if road else None
    if missing := [s.city for s, stay in zip(stops, stays, strict=True) if stay is None]:
        raise ValueError(f"no well rated stays with a price in {', '.join(missing)}")
    for stop, dates in zip(stops, nights, strict=True):
        if (left := (dates[1] - dates[0]).days) < stop.nights:
            stop.nights_there = left
            notes.append(
                f"a night on the way there leaves {left} of the {stop.nights} nights in "
                f"{stop.city}: tell the user"
            )
    stay_price = sum((stay.total_price for stay in stays), Decimal())
    total = stay_price + sum((r.total_price for r in rides), Decimal())
    total += sum(offer.total_price for offer in (flight, road, hire) if offer)
    budget = trip.total_budget()
    card = RouteCard(
        number="",
        name=idea.name,
        why=idea.why,
        stops=stops,
        rides=[_ride(r) for r in rides],
        departure=trip.departure_date,
        back=trip.return_date,
        from_airport=flight.outbound[0].from_airport if flight else None,
        lands_at=flight.outbound[-1].to_airport if flight else None,
        leaves_from=flight.inbound[0].from_airport if flight else None,
        flight_price=flight.total_price if flight else None,
        road_price=road.total_price - (road.hire_price or 0) if road else None,
        road_km=road.km if road else None,
        way_there=road.legs[0] if road and road.from_home else None,
        way_home=road.legs[-1] if road and road.from_home else None,
        hire_price=hire_price,
        camper=trip.transport == "camper",
        hire_missing=trip.rents_car and hire is None,
        stay_price=stay_price,
        total_price=total,
        over_budget=budget is not None and total > budget,
    )
    return card, [f"{idea.name}: {note}" for note in (*notes, *silent, *no_car)]


def _town(city: str) -> str:
    return plain(city.partition(",")[0])


def _wanted_ends(
    idea: RouteIdea, stops: list[RouteStop], ends: tuple[str | None, str | None]
) -> tuple[int | None, int | None, list[str]]:
    """Which stops the user wants as the first and the last one, and what could not be kept."""
    # The model may write the name in either language.
    names = [{_town(a.city), _town(b.city)} for a, b in zip(idea.stops, stops, strict=True)]
    found: list[int | None] = []
    notes = []
    for end, order in zip(ends, (range(len(names)), reversed(range(len(names)))), strict=True):
        at = next((n for n in order if end and _town(end) in names[n]), None)
        found.append(at)
        if end and at is None:
            notes.append(f"{end} is no stop of it, so it does not start or end there")
    first, last = found
    if first is not None and first == last:
        raise ValueError(f"it has to start and end in {ends[0]}, so write that stop at both ends")
    return first, last, notes


def _trip(brief: TripBrief, stops: list[RouteStop], when: When | None) -> TripBrief:
    """The note as if they had already chosen this route. Its nights have to fit the time."""
    route = [Stop(city=s.city, nights=s.nights, by=s.by) for s in stops]
    known = brief.nights
    if brief.departure_date and brief.return_date:
        known = (brief.return_date - brief.departure_date).days
    if known and total_nights(route) != known:
        raise ValueError(f"its nights add up to {total_nights(route)}, and the trip has {known}")
    guess = None if brief.period or brief.departure_date else when
    trip = brief.updated(BriefChanges(route=route, when=guess, nights=total_nights(route)))
    if not (trip.departure_date and trip.return_date):
        raise ValueError("the note has no time, so give when")
    trip = trip.model_copy(update={"adults": trip.adults or 2})
    trip.check()
    return trip


async def _in_order(
    engine: SearchEngine,
    stops: list[RouteStop],
    home: str | None = None,
    first: int | None = None,
    last: int | None = None,
) -> tuple[list[RouteStop], list[str]]:
    """The stops without going back and forth, and what was changed. The model used to get such a
    route back to correct, and often did not, so the user saw fewer routes."""
    places = [stop.city for stop in stops] + ([home] if home else [])
    points = await asyncio.gather(*(engine.where(place) for place in places))
    if stops[0].city == stops[-1].city or None in points:
        return stops, []
    start = points.pop() if home else None
    if not (better := shorter_order(points, start, first, last)):
        return stops, []
    order, saved = better
    # The way to travel belongs to two neighbours, and they may have been parted.
    ways = {frozenset(pair): stops[pair[1]].by for pair in pairwise(range(len(stops)))}
    ordered = [stops[order[0]].model_copy(update={"by": None})] + [
        stops[after].model_copy(update={"by": ways.get(frozenset((before, after)))})
        for before, after in pairwise(order)
    ]
    names = " - ".join(stop.city for stop in ordered)
    why = f"{saved} km shorter than as you wrote it" if saved > 0 else "as the user wants the ends"
    return ordered, [f"the order is now {names}, {why}"]


async def _best_way(
    engine: SearchEngine, trip: TripBrief, asked: bool = False
) -> tuple[list[FlightOffer], TripBrief, list[str]]:
    """Flights for the route, and a hint when it is cheaper back to front.

    The code used to turn such a route round. But the model does not always pass on that the user
    has said where to start or where to go home from, so now the choice is theirs. It is turned only
    when that way has no flights or could not be checked.
    """
    loop = trip.route[0].city == trip.route[-1].city
    fixed = asked or loop or any(stop.by for stop in trip.route)
    ways = [trip]
    if not fixed:
        back = trip.route[::-1]
        ways.append(trip.model_copy(update={"route": back, "destination": back[0].city}))
    # Google's free questions are few, so without Kiwi only the way they proposed gets them.
    answers = await asyncio.gather(
        *(route_flights(engine, way, compare=False, rescue=way is trip) for way in ways),
        return_exceptions=True,
    )
    for found in answers:
        if isinstance(found, BaseException) and not isinstance(found, ProviderError):
            raise found
    if all(isinstance(found, ProviderError) for found in answers):
        raise answers[0]
    options = [
        (flights, way.model_copy(update=dates_from(start, way.route)))
        for way, found in zip(ways, answers, strict=True)
        if not isinstance(found, ProviderError)
        for flights, start, _ in [found]
    ]
    flights, way = next((option for option in options if option[0]), options[0])
    start, end = way.route[0].city, way.route[-1].city
    if start != trip.route[0].city:
        silent = isinstance(answers[0], ProviderError)
        why = "the way it was written could NOT be checked" if silent else "no flights as written"
        return flights, way, [f"turned round, {why}: tell the user"]
    if len(options) == 2 and (back := options[1][0]):
        if back[0].total_price < flights[0].total_price * WORTH_TURNING:
            hint = f"the flights are cheaper the other way round, from {end} to {start}"
            return flights, way, [f"{hint}: offer it as a ready answer, without an amount"]
    return flights, way, []


async def _stay(
    engine: SearchEngine, trip: TripBrief, city: str, check_in: date, check_out: date
) -> StayOffer | None:
    query = trip.model_copy(update={"destination": city}).stay_query(check_in, check_out, RATING)
    return typical((await engine.stays(query)).offers)


def _ride(ride: RideOffer) -> RouteRide:
    return RouteRide(
        mode=ride.mode,
        minutes=ride.minutes,
        seller=ride.seller,
        price=ride.total_price if ride.price_known and not ride.in_road else None,
        in_road=ride.in_road,
    )


def _line(card: RouteCard, brief: TripBrief) -> str:
    """The route as the card shows it, for the model."""
    way = card.stops[0].city + f" {card.stops[0].nights} nights"
    for ride, stop in zip(card.rides, card.stops[1:], strict=True):
        price = f", {ride.price:.0f} PLN" if ride.price is not None else ", PRICE UNKNOWN"
        price = "" if ride.in_road else price
        way += f" -> {ride.mode} {_hours(ride)}{price} -> {stop.city} {stop.nights} nights"
    parts = [f"{card.number} {card.name}", f"{card.departure} to {card.back}", way]
    if card.flight_price is not None:
        parts.append(
            f"flights {card.flight_price:.0f} PLN: {card.from_airport} to {card.lands_at}, home "
            f"from {card.leaves_from}"
        )
    if card.hire_price is not None:
        parts.append(f"hire of the {'camper' if card.camper else 'car'} {card.hire_price:.0f} PLN")
    if card.road_price is not None and card.way_there is None:
        parts.append(
            f"{card.road_km} km by car between the stops, fuel and tolls {card.road_price:.0f} PLN"
        )
    elif card.road_price is not None:
        there, home = card.way_there, card.way_home
        parts.append(
            f"by car from {there.start} {_hours(there)}, home {_hours(home)}, {card.road_km} km "
            f"in all, fuel and tolls {card.road_price:.0f} PLN"
        )
    parts += [f"stays {card.stay_price:.0f} PLN", f"together {card.total_price:.0f} PLN"]
    if any(ride.price is None and not ride.in_road for ride in card.rides):
        parts.append("the rides without a price are NOT in the sum")
    if budget := brief.total_budget():
        parts.append(f"{'OVER' if card.over_budget else 'within'} the budget of {budget} PLN")
    return " | ".join(parts)


def _hours(way: RouteRide | RoadLeg) -> str:
    return f"{way.minutes // 60}h{way.minutes % 60:02}"


def with_route(brief: TripBrief, card: RouteCard) -> TripBrief:
    """The note after the user has chosen a route."""
    route = [Stop(city=s.city, nights=s.nights, by=s.by) for s in card.stops]
    changes = BriefChanges(route=route)
    if brief.period is None:
        # The card showed these dates, so choosing it means agreeing to them.
        changes.departure_date, changes.return_date = card.departure, card.back
    else:
        changes.nights = total_nights(route)
    return brief.updated(changes)


def saved_route(state: dict[str, Any], number: str) -> RouteCard | None:
    saved = (state.get("routes") or {}).get(number)
    return RouteCard.model_validate(saved) if saved else None


ROUTE_TOOLS = [propose_routes]
