"""Finds everything for a trip through several places: the flight to the first one and home from
the last one, the rides between them and a stay in each. Plain code, no language model."""

import asyncio
from collections.abc import Iterable
from dataclasses import dataclass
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
    with_hire,
    with_road,
    without_tiring,
    worth_keeping,
)
from app.agent.hire import find_hires
from app.agent.road import find_road, rides_on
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
from app.search.engine import SearchEngine, is_direct, measure_beach, merge_flights
from app.search.providers.base import ProviderError
from app.search.providers.serpapi import NAME as GOOGLE
from app.search.schemas import (
    FlightOffer,
    FlightQuery,
    RideOffer,
    RideQuery,
    RoadOffer,
    StayOffer,
)
from app.search.tickets import pair_tickets

# Days that get an exact question in both directions when the dates may move.
DATE_OPTIONS = 3
# From each side, so at most a hundred pairs.
WAYS_KEPT = 8
DIRECT_KEPT = 2
# So that its prices are there to choose from, even when eight others are a bit cheaper.
GOOGLE_KEPT = 2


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
    if brief.by_road or brief.rents_car:
        report("Liczę drogę autem, paliwo i opłaty")
    else:
        report("Porównuję pociągi, autobusy, promy i loty między miastami")
    road, legs, silent = await find_way(engine, trip)
    warnings += silent
    if gaps := [
        f"{a.city} – {b.city}" for (a, b), leg in zip(pairwise(route), legs, strict=True) if not leg
    ]:
        return Found(flights=flights[:3], warnings=[*warnings, f"Brak dojazdu: {'; '.join(gaps)}"])
    report(f"Porównuję noclegi{' i ceny wynajmu auta' if brief.rents_car else ' w każdym miejscu'}")
    (stays, problems), (hires, unknown) = await asyncio.gather(
        _stays(engine, trip, _nights_needed(trip, flights, legs)),
        find_hires(engine, trip, best_flights(flights), road),
    )
    warnings += [*problems, *unknown]
    rides = [ride for leg in legs for ride in leg]
    pairs = with_hire(with_road(route_pairs(flights, stays, rides, trip), road), hires)
    if not pairs:
        return Found(flights=flights[:3], rides=rides, warnings=warnings)
    found = shortlist(pairs, trip)
    found.rides = rides
    found.road = road
    found.hires = hires
    found.pool = [
        *flights,
        *rides,
        *worth_keeping(stays, found.stays),
        *([road] if road else []),
        *hires,
    ]
    found.warnings = list(dict.fromkeys(warnings))
    found.dates = trip.departure_date, trip.return_date
    return found


def dates_from(start: date, route: list[Stop]) -> dict[str, date | int]:
    end = start + timedelta(days=total_nights(route))
    return {"departure_date": start, "return_date": end, "flex_days": 0}


async def route_flights(
    engine: SearchEngine, brief: TripBrief, compare: bool = True, rescue: bool = True
) -> tuple[list[FlightOffer], date, list[str]]:
    """Trips made of a flight to the first stop and one home from the last stop, all on the best
    day to start, and that day.

    With compare=False only Kiwi is asked, which is enough for a rough price. When it is silent,
    `rescue` lets Google answer instead. Raises ProviderError when nobody answers.
    """
    start = brief.departure_date
    if brief.flex_days:
        start = await _best_day(engine, brief, 1 if not compare else DATE_OPTIONS)
    exact = brief.model_copy(update=dates_from(start, brief.route))
    google = asyncio.create_task(_ask_google(engine, exact)) if compare else None
    ways = await asyncio.gather(*(_ways(engine, exact, home, compare) for home in brief.origins))
    failed = all(way.failed for way in ways)
    if google is None and failed and rescue:
        google = asyncio.create_task(_ask_google(engine, exact))
    second, warnings = await google if google else ({}, [])
    flights: list[FlightOffer] = []
    for way in ways:
        there, back = second.get(way.home, ([], []))
        found, missing = _pairs(way, there, back, exact)
        flights += found
        warnings += [*way.failed, *missing]
    if not flights and failed:
        raise ProviderError("; ".join(dict.fromkeys(warnings)))
    # A night flight must leave at least one night at the first stop.
    leaving = start + timedelta(days=brief.route[0].nights)
    flights = [f for f in flights if f.dates[0] < leaving]
    flights.sort(key=lambda f: f.total_price)
    if flights and not brief.accept_tiring:
        flights, skipped = without_tiring(flights)
        warnings += skipped
    return flights, start, list(dict.fromkeys(warnings))


async def _best_day(engine: SearchEngine, brief: TripBrief, options: int) -> date:
    """The start of the cheapest pair of flights when the dates may move.

    A question about many days brings only the few cheapest flights, so the best days from each
    side are asked about once more, one by one. A single option is for a rough price: then the
    first answer is enough when it has both ways.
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
    whole = {day: price for day, price in _sums(there, back).items() if _fits(day, brief)}
    if options == 1 and whole:
        return _cheapest(whole)[0]
    half = {day: price for day, price in (there | back).items() if day not in whole}
    days = [*_cheapest(whole), *_cheapest(half)][:options]
    exact = await asyncio.gather(*(look(day) for day in days if _fits(day, brief)))
    sums = {day: price for ways in exact for day, price in _sums(*ways).items()}
    # A calendar is less exact, but it knows more than the middle of the month.
    best = _cheapest(sums or whole or await _calendar(engine, brief))
    return best[0] if best else brief.departure_date


async def _calendar(engine: SearchEngine, brief: TripBrief) -> dict[date, float]:
    """Rough sums of the fares there and home, by the day of the start."""
    nights = timedelta(days=total_nights(brief.route))
    reach = timedelta(days=brief.flex_days)
    start = brief.departure_date
    first, last = max(start - reach, date.today()), start + reach
    there, back = await asyncio.gather(
        engine.cheapest_days(
            _one_way(brief, brief.origins, start, False), brief.origins, False, first, last
        ),
        engine.cheapest_days(
            _one_way(brief, brief.origins, start + nights, True),
            brief.origins,
            True,
            first + nights,
            last + nights,
        ),
    )
    sums = _sums(there, {day - nights: price for day, price in back.items()})
    return {day: price for day, price in sums.items() if _fits(day, brief)}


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


@dataclass
class _Ways:
    """One-way flights from one home and back, and ordinary return ones for a circle."""

    home: str
    there: list[FlightOffer]
    back: list[FlightOffer]
    returns: list[FlightOffer]
    warnings: list[str]
    # Why there is no answer at all about some of them.
    failed: list[str]


async def _ways(engine: SearchEngine, brief: TripBrief, home: str, compare: bool) -> _Ways:
    """When the route ends where it started, an ordinary return ticket is possible too."""
    ways = [
        _one_way(brief, [home], brief.departure_date, False),
        _one_way(brief, [home], brief.return_date, True),
    ]
    circle = brief.route[0].city == brief.route[-1].city
    returns = brief.flight_query().model_copy(update={"origins": [home]})
    answers = await asyncio.gather(
        *(_with_direct(engine, way, compare) for way in ways),
        *([_with_direct(engine, returns, False)] if circle else []),
        return_exceptions=True,
    )
    found: list[list[FlightOffer]] = []
    warnings: list[str] = []
    failed: list[str] = []
    for answer in answers:
        if isinstance(answer, ProviderError):
            failed.append(str(answer))
            found.append([])
        elif isinstance(answer, BaseException):
            raise answer
        else:
            found.append(answer[0])
            warnings += answer[1]
    there, back, *more = found
    return _Ways(home, there, back, more[0] if more else [], warnings, failed)


async def _ask_google(
    engine: SearchEngine, brief: TripBrief
) -> tuple[dict[str, tuple[list[FlightOffer], list[FlightOffer]]], list[str]]:
    homes = brief.origins
    return await engine.google_ways(
        _one_way(brief, homes, brief.departure_date, False),
        _one_way(brief, homes, brief.return_date, True),
        homes,
    )


def _pairs(
    ways: _Ways, more_there: list[FlightOffer], more_back: list[FlightOffer], brief: TripBrief
) -> tuple[list[FlightOffer], list[str]]:
    """Two one-way tickets for each trip, and the ordinary return ones."""
    there = merge_flights([*ways.there, *more_there])
    back = merge_flights([*ways.back, *more_back])
    pairs = [
        pair_tickets(a, b)
        for a in _worth_pairing(there)
        for b in _worth_pairing(back)
        if a.outbound[-1].arrival < b.outbound[0].departure
    ]
    warnings = list(ways.warnings)
    first, last = brief.route[0].city, brief.route[-1].city
    if not (there or ways.failed):
        warnings.append(f"Brak lotów {ways.home} – {first} w dniu {brief.departure_date}")
    if not (back or ways.failed):
        warnings.append(f"Brak lotów {last} – {ways.home} w dniu {brief.return_date}")
    return [*pairs, *ways.returns], warnings


async def _with_direct(
    engine: SearchEngine, query: FlightQuery, compare: bool
) -> tuple[list[FlightOffer], list[str]]:
    """The answer holds only the cheapest flights, and a direct one may be missing among them."""
    # Google gets one question for all homes instead, see route_flights.
    found = await engine.flights(query, compare=compare, google=False)
    offers = found.offers
    if compare and offers and query.max_stops is None and not any(map(is_direct, offers)):
        try:
            direct = await engine.flights(query.model_copy(update={"max_stops": 0}), compare=False)
        except ProviderError:
            return offers, found.warnings
        offers = [*offers, *direct.offers]
    return offers, found.warnings


def _worth_pairing(offers: Iterable[FlightOffer]) -> list[FlightOffer]:
    """Tiring flights go last: otherwise a few cheap ones could push out all the good ones."""
    offers = sorted(offers, key=lambda o: (o.tiring, o.total_price))
    google = [o for o in offers if sold_by(o, GOOGLE)]
    direct = list(filter(is_direct, offers))
    return unique_by_id([*offers[:WAYS_KEPT], *direct[:DIRECT_KEPT], *google[:GOOGLE_KEPT]])


async def find_way(
    engine: SearchEngine, brief: TripBrief, quick: bool = False
) -> tuple[RoadOffer | None, list[list[RideOffer]], list[str]]:
    """The road of their own or hired car with its parts between the stops, or every other way to
    travel there, and warnings."""
    road, warnings = await find_road(engine, brief)
    if road:
        return road, rides_on(road), warnings
    legs, silent = await find_rides(engine, brief, quick)
    return None, legs, [*warnings, *silent]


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
    # A question about campsites has no rating to ask for.
    if brief.transport != "camper":
        wishes += [wish for dates in nights for wish in better_stays(dates)]
    if beaches and brief.transport != "camper":
        wishes += [(dates, "8.0", None, beaches[0]) for dates in nights]
    async with StaySearch(engine, here) as asked:
        stays, _, warnings = await ask_stays(asked, wishes, required=False)
    if not stays:
        what = "kempingów" if brief.transport == "camper" else "noclegów"
        warnings.append(f"Brak {what}: {city}")
    measure_beach(stays, beaches)
    return stays, [*warnings, *unknown]


def sold_by(flight: FlightOffer, provider: str) -> bool:
    return provider in {flight.provider, *(p.provider for p in flight.other_prices)}


def _town(stop: Stop) -> str:
    return stop.city.split(",")[0]
