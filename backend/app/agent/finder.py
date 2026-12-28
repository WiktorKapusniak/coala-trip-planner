"""Finds offers for a trip note and prepares three variants. Plain code, no language model."""

import asyncio
import re
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, time, timedelta
from decimal import Decimal
from functools import partial
from itertools import product
from typing import Any, Self

from app.agent.hire import find_hires, hire_for
from app.agent.road import find_road
from app.agent.state import Near, TripBrief
from app.search.engine import SearchEngine, cheapest_per_dates, is_direct, measure_beach
from app.search.providers.base import ProviderError
from app.search.providers.beaches import Point
from app.search.schemas import (
    FlightOffer,
    FlightResults,
    HireOffer,
    RideOffer,
    RoadOffer,
    Segment,
    StayOffer,
    StayResults,
    TourOffer,
    Wait,
)

DATE_OPTIONS = 3
# A tour of a few days cuts the stay in two, so every pair of dates means four searches.
DATE_OPTIONS_WITH_TOUR = 2
# Better flights are often on other days than the cheapest ones, so those days are searched too.
MORE_DATES = 2
MORE_DATES_WITH_TOUR = 1
GOOD_RATING = 8.0
# A little over the budget is still worth a look. Twice as much is not.
CLOSE_TO_BUDGET = Decimal("1.1")
GREAT_RATING = 8.5
# As good as four stars. Flats have no stars at all, however good they are.
TOP_RATING = 9.0
MIN_REVIEWS = 50
# Saved for each pair of dates besides the well rated stays.
CHEAP_KEPT = 10
# Metres in a straight line that still make a walk.
BEACH_WALK = 800
# Seconds to wait before the stays are asked, and for the whole answer.
BEACH_PATIENCE = 6
BEACH_LIMIT = 20
CENTRE_WALK = 1500
# Other dates are worth mentioning when they are at least this much cheaper.
NEARBY_DAYS = 2
NEARBY_PRICE = Decimal("0.9")
NEARBY_SAVING = 50

# Leaving earlier means a night without sleep, and after midnight there is no way home.
EARLIEST = time(7)
LATEST = time(23, 30)
SHARED = re.compile(
    r"compartid|\bhabitaci[oó]n\b|condivis|partagé|shared|współdziel|hostel|\blitera\b|\bbunk|\bdorms?\b|\bdormitor|capsule",
    re.IGNORECASE,
)

Dates = tuple[date, date]
# Dates, the lowest rating and stars, and a point to look around instead of the centre.
Wish = tuple[Dates, str | None, int | None, Point | None]
Report = Callable[[str], None]
# Variants saved before the tours have only the first two.
OFFER_KEYS = ("flight_id", "stay_id", "after_id", "tour_id", "road_id", "hire_id")
# Only on a route, by the name of the field in a pair.
LISTS = {"more_ids": "more", "ride_ids": "rides"}


@dataclass(frozen=True)
class Pair:
    """A stay and the flight that fits its dates. No flight means travelling on their own, and with
    a road they drive all the way. A hired car waits at the airport.

    With a tour of a few days there are two stays: one before the tour and one after it. On a route
    there is a stay at every stop and a ride between each two of them.
    """

    flight: FlightOffer | None
    stay: StayOffer
    after: StayOffer | None = None
    tour: TourOffer | None = None
    # The stays at the next stops of a route, and the way to each of them.
    more: tuple[StayOffer, ...] = ()
    rides: tuple[RideOffer, ...] = ()
    road: RoadOffer | None = None
    hire: HireOffer | None = None

    @property
    def stays(self) -> list[StayOffer]:
        return [self.stay, *([self.after] if self.after else []), *self.more]

    @property
    def unpriced(self) -> list[RideOffer]:
        """Rides that the user pays for, but no source knows how much."""
        return [ride for ride in self.rides if not ride.price_known]

    @property
    def dates(self) -> Dates:
        return self.stay.check_in, self.stays[-1].check_out

    @property
    def note_dates(self) -> Dates:
        """The days for the trip note. The nights of a route are counted from leaving home."""
        first, last = self.dates
        return (
            self.flight.outbound[0].departure.date() if self.more and self.flight else first
        ), last

    @property
    def total(self) -> Decimal:
        tour = self.tour.total_on(self.stay.check_out) if self.tour else Decimal()
        way = [offer.total_price for offer in (self.flight, self.road, self.hire) if offer]
        return sum((o.total_price for o in (*self.stays, *self.rides)), sum(way, tour))

    @property
    def likely_total(self) -> Decimal:
        """To compare pairs. The rides without a price would otherwise make a route look cheap."""
        return self.total + sum((ride.likely_price for ride in self.unpriced), Decimal())

    @property
    def ids(self) -> dict[str, Any]:
        """What a variant keeps in the database. `of` reads it back."""
        offers = {
            "flight": self.flight,
            "stay": self.stay,
            "after": self.after,
            "tour": self.tour,
            "road": self.road,
            "hire": self.hire,
        }
        ids: dict[str, Any] = {
            f"{name}_id": str(offer.id) if offer else None for name, offer in offers.items()
        }
        if self.more:
            ids |= {key: [str(o.id) for o in getattr(self, name)] for key, name in LISTS.items()}
        return ids

    @classmethod
    def of(cls, variant: dict[str, Any], offers: dict[uuid.UUID, Any]) -> "Pair":
        names = [key.removesuffix("_id") for key in OFFER_KEYS if variant.get(key)]
        lists = {
            name: tuple(offers[uuid.UUID(i)] for i in variant.get(key) or [])
            for key, name in LISTS.items()
        }
        one = {name: offers[uuid.UUID(variant[f"{name}_id"])] for name in names}
        return cls(**{"flight": None} | one | lists)


@dataclass
class Flights:
    """What the flight sources found for the trip note."""

    offers: list[FlightOffer] = field(default_factory=list)
    # Much cheaper ones on days outside the note.
    nearby: list[FlightOffer] = field(default_factory=list)
    # Flights worth knowing about although others are cheaper, by what is good in them.
    notable: dict[str, FlightOffer] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


@dataclass
class Found:
    flights: list[FlightOffer] = field(default_factory=list)
    stays: list[StayOffer] = field(default_factory=list)
    # Every way between the stops of a route, by leg.
    rides: list[RideOffer] = field(default_factory=list)
    # The way by car, the same for every variant.
    road: RoadOffer | None = None
    # Hired cars, for the hours of the flights.
    hires: list[HireOffer] = field(default_factory=list)
    suggestions: dict[str, Pair] = field(default_factory=dict)
    nearby: list[FlightOffer] = field(default_factory=list)
    notable: dict[str, FlightOffer] = field(default_factory=dict)
    # Everything with a price. The model reads only `flights` and `stays`.
    pool: list[FlightOffer | StayOffer | RideOffer | RoadOffer | HireOffer] = field(
        default_factory=list
    )
    airbnb_url: str | None = None
    warnings: list[str] = field(default_factory=list)
    # The days a route was searched for, when the note only says which month.
    dates: Dates | None = None


def offer_ids(variants: Iterable[dict[str, Any]]) -> set[uuid.UUID]:
    found = set()
    for variant in variants:
        found |= {uuid.UUID(variant[key]) for key in OFFER_KEYS if variant.get(key)}
        found |= {uuid.UUID(i) for key in LISTS for i in variant.get(key) or []}
    return found


class StaySearch:
    """Asks every question about stays once, so it can go out before its answer is needed."""

    def __init__(self, engine: SearchEngine, brief: TripBrief) -> None:
        self._engine, self._brief = engine, brief
        self._asked: dict[Wish, asyncio.Task[StayResults]] = {}

    def ask(self, wish: Wish) -> asyncio.Task[StayResults]:
        if wish not in self._asked:
            dates, rating, stars, around = wish
            query = self._brief.stay_query(*dates, rating, stars)
            self._asked[wish] = asyncio.create_task(self._engine.stays(query, around))
        return self._asked[wish]

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        """Drops the questions that turned out to be about the wrong dates."""
        for task in self._asked.values():
            task.cancel()
        await asyncio.gather(*self._asked.values(), return_exceptions=True)


async def find_offers(
    engine: SearchEngine, brief: TripBrief, report: Report, tour: TourOffer | None = None
) -> Found:
    beaches = asyncio.create_task(find_beaches(engine, brief))
    road = asyncio.create_task(find_road(engine, brief))
    async with StaySearch(engine, brief) as stays:
        if brief.transport != "plane" or not brief.flex_days:
            # Trivago needs about eight seconds for a new city and dates, whatever we ask. The
            # flights almost always keep the dates from the note, so do not wait for them.
            for nights in _blocks([None], brief, tour):
                for wish in [(nights, None, None, None), *_better(brief, tour, [nights])]:
                    stays.ask(wish)
        try:
            return await _find_offers(engine, brief, stays, beaches, road, report, tour)
        finally:
            beaches.cancel()
            road.cancel()


async def find_beaches(engine: SearchEngine, brief: TripBrief) -> tuple[list[Point], list[str]]:
    """Beaches around the city, only when they matter, and warnings."""
    if "beach" not in brief.near:
        return [], []
    try:
        return await asyncio.wait_for(engine.beaches(brief.destination), BEACH_LIMIT), []
    except (ProviderError, TimeoutError):
        return [], ["Nie udało się sprawdzić odległości od plaży"]


async def _find_offers(
    engine: SearchEngine,
    brief: TripBrief,
    asked: StaySearch,
    beaches: asyncio.Task[tuple[list[Point], list[str]]],
    by_car: asyncio.Task[tuple[RoadOffer | None, list[str]]],
    report: Report,
    tour: TourOffer | None,
) -> Found:
    air = Flights()
    ways: list[FlightOffer | None] = [None]
    if brief.transport == "plane":
        report("Porównuję ceny lotów")
        air = await _flights(engine, brief)
        ways = _date_options(air, brief, tour)
        if not ways:
            return Found(nearby=air.nearby, warnings=air.warnings)
    flights, nearby, warnings = air.offers, air.nearby, air.warnings

    nights = _blocks(ways, brief, tour)
    if not nights:
        warnings.append("Wycieczka nie mieści się w tych datach")
        return Found(flights=flights[:DATE_OPTIONS], nearby=nearby, warnings=warnings)
    report("Porównuję noclegi" if len(nights) == 1 else "Porównuję noclegi w kilku terminach")
    # The sources look around the centre, and in many cities the beach is far from it.
    shore = None
    if "beach" in brief.near:
        await asyncio.wait({beaches}, timeout=BEACH_PATIENCE)
        shore = next(iter(beaches.result()[0]), None) if beaches.done() else None
    # Good stays on every date as well: a cheap flight can come with a dear week for hotels. With
    # a tour that would be two dozen searches, so there they wait until the best dates are known.
    (stays, airbnb_url, problems), (better, _, more_problems) = await asyncio.gather(
        ask_stays(asked, [(d, None, None, None) for d in nights]),
        ask_stays(asked, _better(brief, tour, nights, shore), required=False),
    )
    warnings += problems + more_problems
    stays = unique_stays([*stays, *better])
    if tour and (pairs := pair_up(flights, stays, brief, tour)):
        report("Sprawdzam noclegi z najlepszymi ocenami")
        cheapest = min(pairs, key=lambda p: p.total)
        best = [(s.check_in, s.check_out) for s in cheapest.stays]
        better, _, problems = await ask_stays(asked, _all_better(best, shore), required=False)
        warnings += problems
        stays = unique_stays([*stays, *better])
    where, unknown = await beaches
    measure_beach(stays, where)
    warnings += unknown
    road, unknown = await by_car
    warnings += unknown
    pairs = pair_up(flights, stays, brief, tour, road)
    if not pairs:
        return Found(
            flights=flights[:DATE_OPTIONS],
            nearby=nearby,
            airbnb_url=airbnb_url,
            warnings=warnings,
        )

    found = shortlist(pairs, brief)
    searched = {way.dates for way in ways if way}
    notable = {what: f for what, f in air.notable.items() if f.dates in searched}
    if brief.rents_car:
        report("Porównuję ceny wynajmu auta")
        hires, unknown = await find_hires(engine, brief, [*found.flights, *notable.values()])
        warnings += unknown
        found = shortlist(with_hire(pairs, hires), brief)
        found.hires = hires
        notable = {what: f for what, f in notable.items() if not hires or hire_for(f, hires)}
    return Found(
        flights=unique_by_id([*found.flights, *notable.values()]),
        stays=found.stays,
        suggestions=found.suggestions,
        nearby=nearby,
        notable=notable,
        road=road,
        hires=found.hires,
        pool=[
            *flights,
            *worth_keeping(stays, found.stays),
            *([road] if road else []),
            *found.hires,
        ],
        airbnb_url=airbnb_url,
        warnings=list(dict.fromkeys(warnings)),
    )


def shortlist(pairs: list[Pair], brief: TripBrief) -> Found:
    """The suggested variants and the few other offers that the model may swap them for."""
    suggestions = suggest(pairs, brief)
    cheapest = suggestions["cheapest"]
    best = [(s.check_in, s.check_out) for s in cheapest.stays]
    flights = unique_by_id([p.flight for p in pairs if p.flight])
    stays = unique_by_id([stay for p in pairs for stay in p.stays])
    return Found(
        flights=_short_flights(flights, cheapest.dates, suggestions),
        stays=_short_stays(stays, best, suggestions, brief),
        suggestions=suggestions,
    )


def worth_keeping(stays: list[StayOffer], shown: list[StayOffer]) -> list[StayOffer]:
    """Every search brings hundreds of stays, and nobody will ever ask for most of them."""
    by_dates: dict[Dates, list[StayOffer]] = {}
    for stay in sorted(stays, key=lambda s: s.total_price):
        by_dates.setdefault((stay.check_in, stay.check_out), []).append(stay)
    cheap = [stay for offers in by_dates.values() for stay in offers[:CHEAP_KEPT]]
    return unique_by_id([*shown, *cheap, *good_stays(stays)])


async def find_more_stays(
    engine: SearchEngine, brief: TripBrief, nights: Iterable[Dates]
) -> list[StayOffer]:
    """Well rated stays away from the centre, where the first search did not look.

    One question about the centre returns the 25 most popular hotels, whatever the page.
    """
    shore, _ = await find_beaches(engine, brief)
    # Places along the whole shore, not four next to each other.
    points = shore[:: max(1, len(shore) // 4)][:4] or await engine.points_around(brief.destination)
    async with StaySearch(engine, brief) as asked:
        wishes: list[Wish] = [(dates, "8.0", None, point) for dates in nights for point in points]
        stays, _, _ = await ask_stays(asked, wishes, required=False)
    measure_beach(stays, shore)
    return stays


def _date_options(air: Flights, brief: TripBrief, tour: TourOffer | None) -> list[FlightOffer]:
    """One flight for each pair of dates that gets a search for stays.

    The cheapest dates often have only flights with two stops, while a day later there is one
    with one stop for a little more. Without stays on that day nobody would ever see it.
    """
    count, more = DATE_OPTIONS, MORE_DATES
    if tour:
        count, more = DATE_OPTIONS_WITH_TOUR, MORE_DATES_WITH_TOUR
    options = cheapest_per_dates(air.offers)[:count]
    budget = brief.total_budget()
    known = {o.dates for o in options}
    for flight in air.notable.values():
        # A flight that takes the whole budget leaves nothing for the stay.
        if more and flight.dates not in known and (not budget or flight.total_price < budget):
            options.append(flight)
            known.add(flight.dates)
            more -= 1
    return options


def better_stays(dates: Dates, around: Point | None = None) -> list[Wish]:
    """Stays for the sensible and the comfortable variant."""
    return [(dates, "8.0", None, around), (dates, "8.5", 4, around)]


def _better(
    brief: TripBrief, tour: TourOffer | None, nights: list[Dates], shore: Point | None = None
) -> list[Wish]:
    """Nothing for a camper: there are no ratings of campsites to ask for."""
    return [] if tour or brief.transport == "camper" else _all_better(nights, shore)


def _all_better(nights: list[Dates], shore: Point | None) -> list[Wish]:
    places = [None, shore] if shore else [None]
    return [wish for around in places for dates in nights for wish in better_stays(dates, around)]


async def _flights(engine: SearchEngine, brief: TripBrief) -> Flights:
    """Flights for the trip note and better ones on nearby dates."""
    query = brief.flight_query()
    # The city they named first is usually home. A cheaper airport would hide it completely.
    home = query.model_copy(update={"origins": query.origins[:1]})
    several = len(query.origins) > 1
    wider = query.model_copy(
        update={
            "flex_days": query.flex_days + NEARBY_DAYS,
            "nights_tolerance": 1,
            # Only to tell the user what they would save outside the time they named.
            "earliest": None,
            "latest": None,
        }
    )
    results, others, *from_home = await asyncio.gather(
        engine.flights(query),
        engine.flights(wider, compare=False),
        *([engine.flights(home, compare=False)] if several else []),
        return_exceptions=True,
    )
    if isinstance(results, BaseException):
        raise results
    offers, warnings = results.offers, results.warnings
    # The list holds only the cheapest flights, and to a far place those often change planes four
    # times. The comfortable variant needs a direct one, or one stop where nobody flies direct.
    if offers and query.max_stops is None:
        limits = [n for n in (0, 1) if not any(stops(o) <= n for o in offers)]
        easier = await asyncio.gather(
            *(
                engine.flights(query.model_copy(update={"max_stops": n}), compare=False)
                for n in limits
            ),
            return_exceptions=True,
        )
        for answer in easier:
            if isinstance(answer, FlightResults):
                offers = [*offers, *answer.offers]
            elif isinstance(answer, ProviderError):
                # Said already when the first search had to do without this source.
                if not any(known.startswith(str(answer)) for known in warnings):
                    warnings = [*warnings, str(answer)]
            else:
                raise answer
    start: set[str] = set()
    for answer in from_home:
        if isinstance(answer, FlightResults):
            known = {o.flight_key for o in offers}
            offers = [*offers, *(o for o in answer.offers if o.flight_key not in known)]
            start = {o.outbound[0].from_airport for o in answer.offers}
        elif not isinstance(answer, ProviderError):
            raise answer
    offers = sorted(offers, key=lambda o: o.total_price)
    if not brief.accept_tiring:
        offers, skipped = without_tiring(offers)
        warnings = [*warnings, *skipped]
    found = Flights(offers, [], _notable(offers, query.origins[0], start), warnings)
    if isinstance(others, FlightResults):
        found.nearby = _better_nearby(offers, others.offers)
    elif not isinstance(others, ProviderError):
        raise others
    return found


def _notable(offers: list[FlightOffer], home: str, airports: set[str]) -> dict[str, FlightOffer]:
    """The cheapest flight of each kind that people gladly pay a little more for."""
    good = [o for o in offers if not o.tiring]
    kinds: dict[str, Callable[[FlightOffer], bool]] = {
        "with at most one stop": lambda o: stops(o) <= 1,
        f"from {home}": lambda o: o.outbound[0].from_airport in airports,
        "direct": is_direct,
    }
    # `offers` are sorted by the price.
    cheapest = {what: next(filter(test, good), None) for what, test in kinds.items()}
    return {what: o for what, o in cheapest.items() if o and o is not offers[0]}


def without_tiring(offers: list[FlightOffer]) -> tuple[list[FlightOffer], list[str]]:
    """Drops flights with a night at an airport or a change of airport, if there are others."""
    good = [o for o in offers if not o.tiring]
    if not good:
        return offers, []
    cheapest = offers[0]
    if not cheapest.tiring:
        return good, []
    saved = good[0].total_price - cheapest.total_price
    return good, [f"Pominąłem lot tańszy o {saved:.0f} zł, bo ma {hardships(cheapest)}"]


def hardships(flight: FlightOffer) -> str:
    waits = [w for w in [*flight.outbound_waits, *flight.inbound_waits] if w.tiring]
    return ", ".join(dict.fromkeys(_hardship(w) for w in waits))


def _hardship(wait: Wait) -> str:
    parts = []
    if wait.overnight:
        parts.append(f"noc na lotnisku {wait.airport}")
    if wait.airport != wait.next_airport:
        parts.append(f"zmianę lotniska {wait.airport}–{wait.next_airport}")
    return " i ".join(parts)


def _better_nearby(offers: list[FlightOffer], others: list[FlightOffer]) -> list[FlightOffer]:
    known = {o.dates for o in offers}
    # `others` come only from Kiwi, so they are compared with what Kiwi wants for the first ones.
    best = min((p for o in offers if not o.tiring and (p := kiwi_price(o))), default=None)
    options = cheapest_per_dates([o for o in others if not o.tiring and o.dates not in known])
    # Another source may be cheaper on their dates. A cheap flight for 14 zł less moves nobody.
    lowest = min((o.total_price for o in offers if not o.tiring), default=None)
    return [
        o
        for o in options
        if (best is None or o.total_price <= best * NEARBY_PRICE)
        and (lowest is None or lowest - o.total_price >= NEARBY_SAVING)
    ][:DATE_OPTIONS]


def kiwi_price(flight: FlightOffer) -> Decimal | None:
    """Only one pair of dates is checked in Google as well, so just this price is comparable."""
    prices = {p.provider: p.total_price for p in [flight, *flight.other_prices]}
    return prices.get("kiwi")


async def ask_stays(
    asked: StaySearch, wishes: list[Wish], required: bool = True
) -> tuple[list[StayOffer], str | None, list[str]]:
    answers = await asyncio.gather(*map(asked.ask, wishes), return_exceptions=True)
    offers: list[StayOffer] = []
    warnings: list[str] = []
    url = None
    for answer in answers:
        if isinstance(answer, StayResults):
            offers += answer.offers
            url = url or answer.airbnb_url
            if not answer.price_floor_confirmed and required:
                warnings.append("Trivago może mieć jeszcze tańszy nocleg")
        elif isinstance(answer, ProviderError):
            warnings.append(str(answer))
        else:
            raise answer
    if required and not any(isinstance(answer, StayResults) for answer in answers):
        raise ProviderError("; ".join(dict.fromkeys(warnings)))
    return unique_stays(offers), url, warnings


def unique_stays(offers: Iterable[StayOffer]) -> list[StayOffer]:
    """The same hotel comes back from several searches, so keep its cheapest price once."""
    best: dict[tuple[str, date, date], StayOffer] = {}
    for offer in sorted(offers, key=lambda o: o.total_price):
        best.setdefault((offer.name, offer.check_in, offer.check_out), offer)
    return list(best.values())


def splits(
    flight: FlightOffer | None, brief: TripBrief, tour: TourOffer | None
) -> list[tuple[Dates, ...]]:
    """The nights that need a bed at the destination: one block, or two around the tour.

    They sleep there once before the tour, in case the flight is late, and once after it, because
    a delay on the road must not cost the flight home.
    """
    first, last = flight.dates if flight else (brief.departure_date, brief.return_date)
    if tour is None:
        return [((first, last),)]
    # Landing at 3 a.m. counts as the night before, but nobody starts a safari that morning.
    landing = flight.outbound[-1].arrival.date() if flight else first
    earliest = landing + timedelta(days=1)
    count = (last - earliest).days - tour.nights
    starts = [earliest + timedelta(days=i) for i in range(count)]
    if tour.departures:
        starts = [s for s in starts if any(d.day == s for d in tour.departures)]
    # Every start would mean two more searches, so only the earliest and the latest are compared.
    picked = dict.fromkeys([*starts[:1], *starts[-1:]])
    return [((first, s), (s + timedelta(days=tour.nights), last)) for s in picked]


def _blocks(
    ways: Iterable[FlightOffer | None], brief: TripBrief, tour: TourOffer | None
) -> list[Dates]:
    """Every block of nights to search for, once."""
    found = (part for way in ways for split in splits(way, brief, tour) for part in split)
    return list(dict.fromkeys(found))


def pair_up(
    flights: Iterable[FlightOffer],
    stays: Iterable[StayOffer],
    brief: TripBrief,
    tour: TourOffer | None = None,
    road: RoadOffer | None = None,
) -> list[Pair]:
    if tour:
        return with_road(_pairs_with_tour(flights, stays, brief, tour), road)
    if brief.transport != "plane":
        return with_road([Pair(None, stay) for stay in stays], road)
    flights = list(flights)
    return [
        Pair(flight, stay)
        for stay in stays
        for flight in flights
        if flight.dates == (stay.check_in, stay.check_out)
    ]


def with_road(pairs: Iterable[Pair], road: RoadOffer | None) -> list[Pair]:
    return [replace(pair, road=road) for pair in pairs]


def with_hire(pairs: Iterable[Pair], hires: Sequence[HireOffer]) -> list[Pair]:
    """Every trip with the car for the hours of its flight. A flight without a known price of a car
    goes away: its sum would only look lower."""
    if not hires:
        return list(pairs)
    return [replace(p, hire=hire) for p in pairs if (hire := hire_for(p.flight, hires))]


def _pairs_with_tour(
    flights: Iterable[FlightOffer], stays: Iterable[StayOffer], brief: TripBrief, tour: TourOffer
) -> list[Pair]:
    by_nights: dict[Dates, list[StayOffer]] = {}
    for stay in stays:
        by_nights.setdefault((stay.check_in, stay.check_out), []).append(stay)
    # Thirty stays before and thirty after make 900 pairs for every flight, so only the ones
    # that could win some variant are combined.
    good = {nights: _contenders(offers, brief) for nights, offers in by_nights.items()}
    ways = [None] if brief.transport != "plane" else [f for f in flights if f.inbound]
    return [
        Pair(flight, stay, after, tour)
        for flight in ways
        for before_tour, after_tour in splits(flight, brief, tour)
        for stay, after in product(good.get(before_tour, []), good.get(after_tour, []))
    ]


def _contenders(stays: list[StayOffer], brief: TripBrief) -> list[StayOffer]:
    pairs = [Pair(None, s) for s in sorted(stays, key=lambda s: s.total_price)]
    picked = pairs[:4] + [p for p in pairs if has_good_stay(p)][:3]
    picked += [p for p in pairs if has_great_stay(p)][:3]
    picked += [p for p in pairs if has_great_stay(p) and has_high_standard(p)][:3]
    if brief.near:
        close = [p for p in pairs if all(NEAR[near_wish(n)](p) for n in brief.near)]
        picked += [p for p in close if has_good_stay(p)][:3]
        picked += [p for p in close if has_great_stay(p)][:3]
    return unique_by_id([p.stay for p in picked])


def suggest(pairs: list[Pair], brief: TripBrief) -> dict[str, Pair]:
    """Cheapest always wins on price alone, sensible is the cheapest that is also good, and
    comfortable uses the budget for what makes the stay better."""
    if not pairs:
        return {}
    chosen = {"cheapest": min(pairs, key=lambda p: p.likely_total)}
    if brief.transport == "camper":
        return chosen | _better_campsites(pairs, chosen["cheapest"])
    for kind in ("sensible", "comfortable"):
        if best := best_left(kind, pairs, chosen.values(), brief):
            chosen[kind] = best
    return chosen


def best_for(kind: str, pairs: list[Pair], taken: list[Pair], brief: TripBrief) -> Pair | None:
    """What a card of this kind is measured by. `taken` starts with the cheapest pair."""
    if brief.transport == "camper" and (best := _better_campsites(pairs, taken[0]).get(kind)):
        return best
    return best_left(kind, pairs, taken, brief)


def _better_campsites(pairs: list[Pair], cheapest: Pair) -> dict[str, Pair]:
    """Nobody rates campsites here, so the kind of the place and its stars have to say enough."""
    found = {}

    def stops(pair: Pair) -> int:
        return sum(s.stopover for s in pair.stays)

    def starred(pair: Pair) -> int:
        return sum((s.stars or 0) >= 4 for s in pair.stays)

    full = min(pairs, key=lambda p: (stops(p), p.likely_total))
    if stops(full) < stops(cheapest):
        found["sensible"] = full
    best = min(pairs, key=lambda p: (-starred(p), stops(p), p.likely_total))
    if starred(best) > max(map(starred, (cheapest, *found.values()))):
        found["comfortable"] = best
    return found


def best_left(
    kind: str, pairs: Iterable[Pair], taken: Iterable[Pair], brief: TripBrief
) -> Pair | None:
    """The best of the pairs that meet the most wishes of this variant.

    Three cards should be three choices, so a hotel that is already on another card may come back
    only with a better flight, and then only when no other hotel is as good. Sometimes there is
    nothing like that, and two honest cards are better than three.
    """
    taken = list(taken)
    left = [
        p
        for p in pairs
        if not (p.flight and p.flight.tiring) and not any(map(partial(repeats, p), taken))
    ]
    if not left:
        return None

    def rank(pair: Pair) -> tuple[tuple[bool, int], bool]:
        return standard(kind, pair, brief), not any(_same_stays(pair, other) for other in taken)

    top = max(map(rank, left))
    equal = [p for p in left if rank(p) == top]
    budget = brief.total_budget()
    if budget and min(p.likely_total for p in equal) > budget:
        # All the wishes at once can cost twice the budget. A decent stay close to it says more.
        close = [p for p in left if fits_budget(p, budget) and _has_decent_stay(p)]
        if close:
            top = max(map(rank, close))
            equal = [p for p in close if rank(p) == top]
    if kind != "comfortable":
        return min(equal, key=lambda p: p.likely_total)
    full = Decimal(brief.total_budget() or 2 * min(p.likely_total for p in left))
    affordable = [p for p in equal if p.likely_total <= full]
    if not affordable:
        return min(equal, key=lambda p: p.likely_total)
    # More money has to buy something: a tenth of the budget is worth a 0.3 better rating, because
    # nobody notices less. With a big budget one more star used to cost 3000 zł.
    return max(
        affordable,
        key=lambda p: (_comfort(p) - 3 * float(p.likely_total / full), -p.likely_total),
    )


def fits_budget(pair: Pair, budget: int) -> bool:
    return pair.likely_total <= budget * CLOSE_TO_BUDGET


def repeats(pair: Pair, other: Pair) -> bool:
    """The same hotel without a better flight: a second card would say nothing new."""
    return _same_stays(pair, other) and not (flight_gains(pair, other) or ride_gains(pair, other))


def _same_stays(pair: Pair, other: Pair) -> bool:
    return [s.name for s in pair.stays] == [s.name for s in other.stays]


def flight_gains(pair: Pair, other: Pair) -> list[str]:
    """What is better in the flight of the first pair, in Polish, for the card."""
    mine, theirs = pair.flight, other.flight
    if not mine or not theirs or mine.id == theirs.id:
        return []
    found = []
    if is_direct(mine) and not is_direct(theirs):
        found.append("lot bez przesiadek")
    elif stops(mine) < stops(theirs):
        found.append(f"mniej przesiadek w jedną stronę: {stops(mine)} zamiast {stops(theirs)}")
    if has_easy_flight(pair) and not has_easy_flight(other):
        found.append("wygodniejsze godziny lotu")
    if returns_elsewhere(theirs) and not returns_elsewhere(mine):
        found.append("powrót na to samo lotnisko")
    return found


def same_unpriced(pair: Pair, other: Pair) -> bool:
    """Whether the totals leave out the same rides, so that the difference means something."""
    return {r.id for r in pair.unpriced} == {r.id for r in other.unpriced}


def ride_gains(pair: Pair, other: Pair) -> list[str]:
    """What is better on the way between the stops, in Polish, for the card."""
    if not (pair.rides and other.rides):
        return []
    saved = (sum(r.minutes for r in other.rides) - sum(r.minutes for r in pair.rides)) // 60
    return [f"przejazdy krótsze razem o {saved} h"] if saved >= 1 else []


def _comfort(pair: Pair) -> float:
    return sum(map(comfort, pair.stays)) / len(pair.stays)


def comfort(stay: StayOffer) -> float:
    """Points for what makes a good stay even better. One point is one point of the rating."""
    extras = {5: 1.0, 4: 0.6}.get(stay.stars or 0, 0)
    extras += 0.4 * stay.with_breakfast + 0.3 * stay.free_cancellation
    return min(stay.rating or 0, 9.6) + extras


def strengths(kind: str, pair: Pair, brief: TripBrief) -> list[str]:
    """What this pair offers out of the things that matter for the variant and the user."""
    wishes = WISHES[kind] | {name: NEAR[name] for name in map(near_wish, brief.near)}
    return [name for name, test in wishes.items() if test(pair)]


def standard(kind: str, pair: Pair, brief: TripBrief) -> tuple[bool, int]:
    """More is better. A good stay goes first: nothing makes up for a bad one."""
    found = strengths(kind, pair, brief)
    return next(iter(WISHES[kind])) in found, len(found)


def near_wish(what: Near) -> str:
    return f"close to the {what}"


def is_shared(stay: StayOffer) -> bool:
    """A room in somebody's flat or a hostel. The name says it, or the kind of the stay: many
    hostels do not call themselves one."""
    return stay.stay_type == "hostel" or bool(SHARED.search(stay.name))


def is_close_to_wishes(stay: StayOffer, near: Iterable[Near]) -> bool:
    return all(NEAR[near_wish(wish)](Pair(None, stay)) for wish in near)


def is_close(metres: int | None, walk: int) -> bool:
    return metres is not None and metres <= walk


def returns_elsewhere(flight: FlightOffer) -> bool:
    """Home to another airport than they left from: a car left there would be a problem."""
    return bool(flight.inbound) and (
        flight.outbound[0].from_airport != flight.inbound[-1].to_airport
    )


def _is_rated(stay: StayOffer, rating: float) -> bool:
    return (stay.rating or 0) >= rating and (stay.reviews or 0) >= MIN_REVIEWS


def has_good_stay(pair: Pair) -> bool:
    return all(_is_rated(s, GOOD_RATING) and not is_shared(s) for s in pair.stays)


def _has_decent_stay(pair: Pair) -> bool:
    """Well rated, also by few guests: the card warns about that."""
    return all((s.rating or 0) >= GOOD_RATING and not is_shared(s) for s in pair.stays)


def has_great_stay(pair: Pair) -> bool:
    return all(_is_rated(s, GREAT_RATING) and not is_shared(s) for s in pair.stays)


def has_high_standard(pair: Pair) -> bool:
    return all((s.stars or 0) >= 4 or _is_rated(s, TOP_RATING) for s in pair.stays)


def _has_same_airport(pair: Pair) -> bool:
    return pair.flight is None or not returns_elsewhere(pair.flight)


def _has_direct_flight(pair: Pair) -> bool:
    return pair.flight is None or is_direct(pair.flight)


def _has_few_stops(pair: Pair) -> bool:
    return pair.flight is None or stops(pair.flight) <= 1


def stops(flight: FlightOffer) -> int:
    """Changes of plane on the way there or back, whichever has more."""
    return max(len(flight.outbound), len(flight.inbound)) - 1


def has_easy_flight(pair: Pair) -> bool:
    return pair.flight is None or is_easy(pair.flight)


def is_easy(flight: FlightOffer) -> bool:
    """At most one stop with a safe wait, no leaving at dawn and no landing at night."""
    legs = [leg for leg in (flight.outbound, flight.inbound) if leg]
    return all(
        len(leg) <= 2
        and leg[0].departure.time() >= EARLIEST
        and time(6) <= leg[-1].arrival.time() <= LATEST
        for leg in legs
    ) and all(_is_safe_wait(leg) for leg in legs if len(leg) == 2)


def _is_safe_wait(leg: list[Segment]) -> bool:
    """Two airlines usually mean separate tickets, so a late first flight can cost the second."""
    minutes = (leg[1].departure - leg[0].arrival).total_seconds() / 60
    shortest = 60 if leg[0].carrier == leg[1].carrier else 120
    return shortest <= minutes <= 300


def _short_flights(
    flights: list[FlightOffer], best: Dates, suggestions: dict[str, Pair]
) -> list[FlightOffer]:
    """The model reads only a handful: every extra line costs tokens in each later question."""
    same_dates = [f for f in flights if f.dates == best]
    picked = [p.flight for p in suggestions.values() if p.flight]
    picked += cheapest_per_dates(flights)[:DATE_OPTIONS]
    picked += same_dates[:3] + [f for f in same_dates if is_direct(f)][:3]
    return unique_by_id(picked)


def _short_stays(
    stays: list[StayOffer], best: list[Dates], suggestions: dict[str, Pair], brief: TripBrief
) -> list[StayOffer]:
    picked = [stay for pair in suggestions.values() for stay in pair.stays]
    for nights in best:
        same_dates = [s for s in stays if (s.check_in, s.check_out) == nights]
        pairs = [Pair(None, s) for s in same_dates]
        picked += same_dates[:3]
        picked += good_stays(same_dates)[:4]
        close = [p.stay for p in pairs if all(NEAR[near_wish(n)](p) for n in brief.near)]
        picked += good_stays(close)[:4] if brief.near else []
        picked += [p.stay for p in pairs if has_great_stay(p) and has_high_standard(p)][:3]
    picked += cheapest_stays(stays).values()
    picked += cheapest_stays(good_stays(stays)).values()
    return unique_by_id(picked)


def cheapest_stays(stays: Iterable[StayOffer]) -> dict[Dates, StayOffer]:
    found: dict[Dates, StayOffer] = {}
    for stay in sorted(stays, key=lambda s: s.total_price):
        found.setdefault((stay.check_in, stay.check_out), stay)
    return found


def good_stays(stays: Iterable[StayOffer]) -> list[StayOffer]:
    """Those good enough for the sensible variant."""
    return [s for s in stays if has_good_stay(Pair(None, s))]


def unique_by_id[T: (FlightOffer, StayOffer)](offers: list[T]) -> list[T]:
    return sorted({o.id: o for o in offers}.values(), key=lambda o: o.total_price)


NEAR: dict[str, Callable[[Pair], bool]] = {
    near_wish("beach"): lambda pair: all(is_close(s.beach_m, BEACH_WALK) for s in pair.stays),
    near_wish("centre"): lambda pair: all(is_close(s.centre_m, CENTRE_WALK) for s in pair.stays),
}

WISHES: dict[str, dict[str, Callable[[Pair], bool]]] = {
    "sensible": {
        "stay rated 8.0 or more": has_good_stay,
        "easy flight hours": has_easy_flight,
        "home to the same airport": _has_same_airport,
    },
    "comfortable": {
        "stay rated 8.5 or more": has_great_stay,
        "direct flight": _has_direct_flight,
        "at most one stop each way": _has_few_stops,
        "easy flight hours": has_easy_flight,
        "home to the same airport": _has_same_airport,
        "4 stars or a rating of 9": has_high_standard,
    },
}
