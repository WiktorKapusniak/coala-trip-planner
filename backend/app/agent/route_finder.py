"""Finds everything for a trip through several places: the flight to the first one and home from
the last one, the rides between them and a stay in each. Plain code, no language model."""

import asyncio
from collections.abc import Iterable
from datetime import date, timedelta
from itertools import pairwise

from app.agent.finder import (
    Dates,
    Found,
    Report,
    StaySearch,
    Wish,
    ask_stays,
    better_stays,
    find_beaches,
    shortlist,
    unique_by_id,
    without_tiring,
    worth_keeping,
)
from app.agent.route import (
    KINDS,
    allowed_modes,
    best_flights,
    nights_of,
    pick_rides,
    ride_days,
    route_pairs,
    total_nights,
)
from app.agent.state import Stop, TripBrief
from app.search.engine import SearchEngine, is_direct, measure_beach
from app.search.providers.base import ProviderError
from app.search.schemas import FlightOffer, FlightQuery, RideOffer, RideQuery, StayOffer
from app.search.tickets import pair_tickets

# Days that get an exact question in both directions when the dates may move.
DATE_OPTIONS = 3
# From each side, so at most a hundred pairs.
WAYS_KEPT = 8
DIRECT_KEPT = 2


async def find_route_offers(engine: SearchEngine, brief: TripBrief, report: Report) -> Found:
    route = brief.route
    flights: list[FlightOffer] = []
    warnings: list[str] = []
    start = brief.departure_date
    if brief.transport == "plane":
        report(f"Szukam lotów, przylot: {_town(route[0])}, powrót: {_town(route[-1])}")
        flights, start, warnings = await route_flights(engine, brief)
        if not flights:
            return Found(warnings=warnings)
    # Everything below is about these exact days.
    trip = brief.model_copy(update=dates_from(start, route))
    report("Porównuję pociągi, autobusy, promy i loty między miastami")
    legs, silent = await find_rides(engine, trip)
    warnings += silent
    if gaps := [
        f"{a.city} – {b.city}" for (a, b), leg in zip(pairwise(route), legs, strict=True) if not leg
    ]:
        return Found(flights=flights[:3], warnings=[*warnings, f"Brak dojazdu: {'; '.join(gaps)}"])
    report("Porównuję noclegi w każdym miejscu")
    stays, problems = await _stays(engine, trip, _nights_needed(trip, flights, legs))
    warnings += problems
    rides = [ride for leg in legs for ride in leg]
    pairs = route_pairs(flights, stays, rides, trip)
    if not pairs:
        return Found(flights=flights[:3], rides=rides, warnings=warnings)
    found = shortlist(pairs, trip)
    found.rides = rides
    found.pool = [*flights, *rides, *worth_keeping(stays, found.stays)]
    found.warnings = list(dict.fromkeys(warnings))
    found.dates = trip.departure_date, trip.return_date
    return found


def dates_from(start: date, route: list[Stop]) -> dict[str, date | int]:
    end = start + timedelta(days=total_nights(route))
    return {"departure_date": start, "return_date": end, "flex_days": 0}


async def route_flights(
    engine: SearchEngine, brief: TripBrief, compare: bool = True
) -> tuple[list[FlightOffer], date, list[str]]:
    """Trips made of a flight to the first stop and one home from the last stop, all on the best
    day to start, and that day.

    With compare=False only Kiwi is asked, which is enough for a rough price.
    """
    start = brief.departure_date
    if brief.flex_days:
        start = await _best_day(engine, brief)
    exact = brief.model_copy(update=dates_from(start, brief.route))
    answers = await asyncio.gather(
        # Only the first city, usually home, gets the comparison that has a monthly limit.
        *(
            _there_and_back(engine, exact, home, compare and not number)
            for number, home in enumerate(brief.origins)
        ),
        return_exceptions=True,
    )
    flights: list[FlightOffer] = []
    warnings: list[str] = []
    for answer in answers:
        if isinstance(answer, tuple):
            flights += answer[0]
            warnings += answer[1]
        elif isinstance(answer, ProviderError):
            warnings.append(str(answer))
        else:
            raise answer
    if not flights and len(warnings) >= len(answers) and compare:
        raise ProviderError("; ".join(dict.fromkeys(warnings)))
    # A night flight must leave at least one night at the first stop.
    leaving = start + timedelta(days=brief.route[0].nights)
    flights = [f for f in flights if f.dates[0] < leaving]
    flights.sort(key=lambda f: f.total_price)
    if flights and not brief.accept_tiring:
        flights, skipped = without_tiring(flights)
        warnings += skipped
    return flights, start, list(dict.fromkeys(warnings))


async def _best_day(engine: SearchEngine, brief: TripBrief) -> date:
    """The start of the cheapest pair of flights when the dates may move.

    A question about many days brings only the few cheapest flights, so the best days from each
    side are asked about once more, one by one.
    """
    nights = timedelta(days=total_nights(brief.route))

    async def look(day: date | None) -> tuple[dict[date, float], dict[date, float]]:
        """The cheapest flights there and home, both by the day of the start."""
        there, back = await asyncio.gather(
            _cheapest_by_day(engine, brief, day, home=False),
            _cheapest_by_day(engine, brief, day, home=True),
        )
        return there, {leaves - nights: price for leaves, price in back.items()}

    there, back = await look(None)
    whole = _sums(there, back)
    half = {day: price for day, price in (there | back).items() if day not in whole}
    days = [*_cheapest(whole)[:DATE_OPTIONS], *_cheapest(half)[:DATE_OPTIONS]]
    exact = await asyncio.gather(*(look(day) for day in days if _fits(day, brief)))
    sums = {day: price for ways in exact for day, price in _sums(*ways).items()}
    return _cheapest(sums)[0] if sums else brief.departure_date


def _sums(there: dict[date, float], back: dict[date, float]) -> dict[date, float]:
    return {day: there[day] + back[day] for day in there.keys() & back.keys()}


def _cheapest(prices: dict[date, float]) -> list[date]:
    return sorted(prices, key=prices.__getitem__)


def _fits(start: date, brief: TripBrief) -> bool:
    query = brief.flight_query()
    return query.allows(start, start + timedelta(days=total_nights(brief.route)))


async def _cheapest_by_day(
    engine: SearchEngine, brief: TripBrief, day: date | None, home: bool
) -> dict[date, float]:
    nights = timedelta(days=total_nights(brief.route))
    if day is None:
        flex, day = brief.flex_days, brief.departure_date
    else:
        flex = 0
    query = _one_way(brief, brief.origins, day + nights if home else day, home, flex)
    questions = [query]
    if home and len(brief.origins) > 1:
        questions = [query.model_copy(update={"destination": o}) for o in brief.origins]
    found: dict[date, float] = {}
    answers = await asyncio.gather(
        *(engine.flights(q, compare=False) for q in questions), return_exceptions=True
    )
    for answer in answers:
        if isinstance(answer, ProviderError):
            continue
        if isinstance(answer, BaseException):
            raise answer
        for offer in answer.offers:
            leaves = offer.outbound[0].departure.date()
            if offer.tiring and not brief.accept_tiring:
                continue
            found[leaves] = min(found.get(leaves, float("inf")), float(offer.total_price))
    return found


def _one_way(
    brief: TripBrief, homes: list[str], day: date, home: bool, flex: int = 0
) -> FlightQuery:
    """A flight to the first stop, or home from the last one."""
    limits = {}
    if flex and brief.period:
        nights = timedelta(days=total_nights(brief.route))
        shift = nights if home else timedelta()
        limits = {
            "earliest": brief.period.first + shift,
            "latest": brief.period.last - nights + shift,
        }
    return FlightQuery(
        **limits,
        origins=[brief.route[-1].city] if home else homes,
        destination=homes[0] if home else brief.route[0].city,
        departure_date=day,
        flex_days=flex,
        adults=brief.adults,
        children=len(brief.children_ages),
        cabin_bags=brief.cabin_bags,
        checked_bags=brief.checked_bags,
        max_stops=brief.max_stops,
    )


async def _there_and_back(
    engine: SearchEngine, brief: TripBrief, home: str, compare: bool
) -> tuple[list[FlightOffer], list[str]]:
    """Two one-way tickets. When the route ends where it started, also an ordinary return one."""
    start, end = brief.departure_date, brief.return_date
    ways = [_one_way(brief, [home], start, False), _one_way(brief, [home], end, True)]
    circle = brief.route[0].city == brief.route[-1].city
    returns = brief.flight_query().model_copy(update={"origins": [home]})
    (there, some), (back, other), *more = await asyncio.gather(
        *(_with_direct(engine, way, compare) for way in ways),
        *([_with_direct(engine, returns, False)] if circle else []),
    )
    pairs = [
        pair_tickets(a, b)
        for a in _worth_pairing(there)
        for b in _worth_pairing(back)
        if a.outbound[-1].arrival < b.outbound[0].departure
    ]
    warnings = [*some, *other]
    if not there:
        warnings.append(f"Brak lotów {home} – {brief.route[0].city} w dniu {start}")
    if not back:
        warnings.append(f"Brak lotów {brief.route[-1].city} – {home} w dniu {end}")
    return [*pairs, *(offer for offers, _ in more for offer in offers)], warnings


async def _with_direct(
    engine: SearchEngine, query: FlightQuery, compare: bool
) -> tuple[list[FlightOffer], list[str]]:
    """The answer holds only the cheapest flights, and a direct one may be missing among them."""
    found = await engine.flights(query, compare=compare)
    offers = found.offers
    if offers and query.max_stops is None and not any(map(is_direct, offers)):
        try:
            direct = await engine.flights(query.model_copy(update={"max_stops": 0}), compare=False)
        except ProviderError:
            return offers, found.warnings
        offers = [*offers, *direct.offers]
    return offers, found.warnings


def _worth_pairing(offers: Iterable[FlightOffer]) -> list[FlightOffer]:
    """Tiring flights go last: otherwise a few cheap ones could push out all the good ones."""
    offers = sorted(offers, key=lambda o: (o.tiring, o.total_price))
    return unique_by_id([*offers[:WAYS_KEPT], *list(filter(is_direct, offers))[:DIRECT_KEPT]])


async def find_rides(
    engine: SearchEngine, brief: TripBrief, quick: bool = False
) -> tuple[list[list[RideOffer]], list[str]]:
    """Every way from each stop to the next one, on the day they move, and warnings."""
    moves = zip(pairwise(brief.route), ride_days(brief.route, brief.departure_date), strict=True)
    answers = await asyncio.gather(
        *(
            engine.rides(
                RideQuery(
                    start=a.city,
                    end=b.city,
                    day=day,
                    adults=brief.adults,
                    children=len(brief.children_ages),
                    by_car="car" in allowed_modes(brief),
                ),
                quick,
            )
            for (a, b), day in moves
        )
    )
    return [rides for rides, _ in answers], [w for _, silent in answers for w in silent]


def _nights_needed(
    brief: TripBrief, flights: list[FlightOffer], legs: list[list[RideOffer]]
) -> dict[str, list[Dates]]:
    """Every block of nights that some variant may need, by the town."""
    start = brief.departure_date
    landings = {f.dates[0] for f in best_flights(flights)} or {start}
    ways = [pick_rides(kind, legs, brief) for kind in KINDS]
    by_day = [[r for r in leg if not r.nights] or leg for leg in legs]
    ways += [pick_rides(kind, by_day, brief) for kind in KINDS]
    needed: dict[str, dict[Dates, None]] = {}
    for landing in landings:
        for rides in ways:
            for stop, nights in zip(
                brief.route, nights_of(brief.route, start, landing, rides) or [], strict=False
            ):
                needed.setdefault(stop.city, {})[nights] = None
    return {city: list(nights) for city, nights in needed.items()}


async def _stays(
    engine: SearchEngine, brief: TripBrief, needed: dict[str, list[Dates]]
) -> tuple[list[StayOffer], list[str]]:
    answers = await asyncio.gather(
        *(_stays_in(engine, brief, city, nights) for city, nights in needed.items())
    )
    stays = [stay for found, _ in answers for stay in found]
    return stays, [warning for _, warnings in answers for warning in warnings]


async def _stays_in(
    engine: SearchEngine, brief: TripBrief, city: str, nights: list[Dates]
) -> tuple[list[StayOffer], list[str]]:
    here = brief.model_copy(update={"destination": city, "route": []})
    beaches, unknown = await find_beaches(engine, here)
    wishes: list[Wish] = [(dates, None, None, None) for dates in nights]
    wishes += [wish for dates in nights for wish in better_stays(dates)]
    if beaches:
        wishes += [(dates, "8.0", None, beaches[0]) for dates in nights]
    async with StaySearch(engine, here) as asked:
        stays, _, warnings = await ask_stays(asked, wishes, required=False)
    if not stays:
        warnings.append(f"Brak noclegów: {city}")
    measure_beach(stays, beaches)
    return stays, [*warnings, *unknown]


def _town(stop: Stop) -> str:
    return stop.city.split(",")[0]
