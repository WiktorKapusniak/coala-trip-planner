"""Finds offers for a trip note and prepares three variants. Plain code, no language model."""

import asyncio
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, time
from decimal import Decimal
from typing import Self

from app.agent.state import Near, TripBrief
from app.search.engine import SearchEngine, cheapest_per_dates, is_direct, measure_beach
from app.search.providers.base import ProviderError
from app.search.providers.beaches import Point
from app.search.schemas import FlightOffer, FlightResults, Segment, StayOffer, StayResults, Wait

DATE_OPTIONS = 3
GOOD_RATING = 8.0
GREAT_RATING = 8.5
# As good as four stars. Flats have no stars at all, however good they are.
TOP_RATING = 9.0
MIN_REVIEWS = 50
# Metres in a straight line that still make a walk.
BEACH_WALK = 800
# Seconds to wait before the stays are asked, and for the whole answer.
BEACH_PATIENCE = 6
BEACH_LIMIT = 20
CENTRE_WALK = 1500
# Other dates are worth mentioning when they are at least this much cheaper.
NEARBY_DAYS = 2
NEARBY_PRICE = Decimal("0.9")

# Leaving earlier means a night without sleep, and after midnight there is no way home.
EARLIEST = time(7)
LATEST = time(23, 30)
SHARED = re.compile(
    r"compartid|\bhabitaci[oó]n\b|condivis|partagé|shared|współdziel|hostel|\blitera\b|\bbunk|\bdorms?\b|\bdormitor|capsule",
    re.IGNORECASE,
)

Dates = tuple[date, date]
# Dates, the lowest rating and the lowest number of stars.
# Dates, the lowest rating and stars, and a point to look around instead of the centre.
Wish = tuple[Dates, str | None, int | None, Point | None]
Report = Callable[[str], None]


@dataclass(frozen=True)
class Pair:
    """A stay and the flight that fits its dates. No flight means travelling on their own."""

    flight: FlightOffer | None
    stay: StayOffer

    @property
    def total(self) -> Decimal:
        return self.stay.total_price + (self.flight.total_price if self.flight else 0)


@dataclass
class Found:
    flights: list[FlightOffer] = field(default_factory=list)
    stays: list[StayOffer] = field(default_factory=list)
    suggestions: dict[str, Pair] = field(default_factory=dict)
    nearby: list[FlightOffer] = field(default_factory=list)
    airbnb_url: str | None = None
    warnings: list[str] = field(default_factory=list)


class _Stays:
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


async def find_offers(engine: SearchEngine, brief: TripBrief, report: Report) -> Found:
    beaches = asyncio.create_task(_beaches(engine, brief))
    async with _Stays(engine, brief) as stays:
        if brief.transport == "own" or not brief.flex_days:
            # Trivago needs about eight seconds for a new city and dates, whatever we ask. The
            # flights almost always keep the dates from the note, so do not wait for them.
            dates = (brief.departure_date, brief.return_date)
            for wish in [(dates, None, None, None), *_better(dates)]:
                stays.ask(wish)
        try:
            return await _find_offers(engine, brief, stays, beaches, report)
        finally:
            beaches.cancel()


async def _beaches(engine: SearchEngine, brief: TripBrief) -> tuple[list[Point], list[str]]:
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
    asked: _Stays,
    beaches: asyncio.Task[tuple[list[Point], list[str]]],
    report: Report,
) -> Found:
    flights: list[FlightOffer] = []
    nearby: list[FlightOffer] = []
    warnings: list[str] = []
    if brief.transport == "plane":
        report("Porównuję ceny lotów")
        flights, nearby, warnings = await _flights(engine, brief)
        by_dates = cheapest_per_dates(flights)[:DATE_OPTIONS]
        if not by_dates:
            return Found(nearby=nearby, warnings=warnings)
        dates = [offer.dates for offer in by_dates]
    else:
        dates = [(brief.departure_date, brief.return_date)]

    # Good stays on every date as well: a cheap flight can come with a dear week for hotels.
    report("Porównuję noclegi" if len(dates) == 1 else "Porównuję noclegi w kilku terminach")
    wishes = [wish for d in dates for wish in _better(d)]
    # The sources look around the centre, and in many cities the beach is far from it.
    if "beach" in brief.near:
        await asyncio.wait({beaches}, timeout=BEACH_PATIENCE)
        if beaches.done() and (shore := beaches.result()[0]):
            wishes += [wish for d in dates for wish in _better(d, shore[0])]
    (stays, airbnb_url, problems), (better, _, more_problems) = await asyncio.gather(
        _stays(asked, [(d, None, None, None) for d in dates]),
        _stays(asked, wishes, required=False),
    )
    warnings += problems + more_problems
    stays = unique_stays([*stays, *better])
    where, unknown = await beaches
    measure_beach(stays, where)
    warnings += unknown
    pairs = pair_up(flights, stays, brief)
    if not pairs:
        return Found(
            flights=flights[:DATE_OPTIONS],
            nearby=nearby,
            airbnb_url=airbnb_url,
            warnings=warnings,
        )

    suggestions = suggest(pairs, brief)
    cheapest = suggestions["cheapest"].stay
    best = (cheapest.check_in, cheapest.check_out)
    return Found(
        flights=_short_flights(flights, best, suggestions),
        stays=_short_stays(stays, best, suggestions, brief),
        suggestions=suggestions,
        nearby=nearby,
        airbnb_url=airbnb_url,
        warnings=list(dict.fromkeys(warnings)),
    )


def _better(dates: Dates, around: Point | None = None) -> list[Wish]:
    """Stays for the sensible and the comfortable variant."""
    return [(dates, "8.0", None, around), (dates, "8.5", 4, around)]


async def _flights(
    engine: SearchEngine, brief: TripBrief
) -> tuple[list[FlightOffer], list[FlightOffer], list[str]]:
    """Flights for the trip note, better ones on nearby dates, and warnings."""
    query = brief.flight_query()
    wider = query.model_copy(
        update={"flex_days": min(7, query.flex_days + NEARBY_DAYS), "nights_tolerance": 1}
    )
    results, others = await asyncio.gather(
        engine.flights(query), engine.flights(wider, compare=False), return_exceptions=True
    )
    if isinstance(results, BaseException):
        raise results
    offers, warnings = results.offers, results.warnings
    # The list holds only the cheapest flights. If none is direct, ask for direct ones as well,
    # because the comfortable variant needs them.
    if offers and query.max_stops is None and not any(is_direct(o) for o in offers):
        try:
            direct = await engine.flights(query.model_copy(update={"max_stops": 0}), compare=False)
            offers = [*offers, *direct.offers]
        except ProviderError as error:
            warnings = [*warnings, str(error)]
    offers = sorted(offers, key=lambda o: o.total_price)
    if not brief.accept_tiring:
        offers, skipped = _without_tiring(offers)
        warnings = [*warnings, *skipped]
    if isinstance(others, FlightResults):
        return offers, _better_nearby(offers, others.offers), warnings
    if not isinstance(others, ProviderError):
        raise others
    return offers, [], warnings


def _without_tiring(offers: list[FlightOffer]) -> tuple[list[FlightOffer], list[str]]:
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
    return [o for o in options if best is None or o.total_price <= best * NEARBY_PRICE][
        :DATE_OPTIONS
    ]


def kiwi_price(flight: FlightOffer) -> Decimal | None:
    """Only one pair of dates is checked in Google as well, so just this price is comparable."""
    prices = {p.provider: p.total_price for p in [flight, *flight.other_prices]}
    return prices.get("kiwi")


async def _stays(
    asked: _Stays, wishes: list[Wish], required: bool = True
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
    if required and url is None:
        raise ProviderError("; ".join(dict.fromkeys(warnings)))
    return unique_stays(offers), url, warnings


def unique_stays(offers: Iterable[StayOffer]) -> list[StayOffer]:
    """The same hotel comes back from several searches, so keep its cheapest price once."""
    best: dict[tuple[str, date, date], StayOffer] = {}
    for offer in sorted(offers, key=lambda o: o.total_price):
        best.setdefault((offer.name, offer.check_in, offer.check_out), offer)
    return list(best.values())


def pair_up(
    flights: Iterable[FlightOffer], stays: Iterable[StayOffer], brief: TripBrief
) -> list[Pair]:
    if brief.transport == "own":
        return [Pair(None, stay) for stay in stays]
    flights = list(flights)
    return [
        Pair(flight, stay)
        for stay in stays
        for flight in flights
        if flight.dates == (stay.check_in, stay.check_out)
    ]


def suggest(pairs: list[Pair], brief: TripBrief) -> dict[str, Pair]:
    """Cheapest always wins on price alone, sensible is the cheapest that is also good, and
    comfortable uses the budget for what makes the stay better."""
    if not pairs:
        return {}
    chosen = {"cheapest": min(pairs, key=lambda p: p.total)}
    for kind in ("sensible", "comfortable"):
        if best := best_left(kind, pairs, chosen.values(), brief):
            chosen[kind] = best
    return chosen


def best_left(
    kind: str, pairs: Iterable[Pair], taken: Iterable[Pair], brief: TripBrief
) -> Pair | None:
    """The best of the pairs that meet the most wishes of this variant.

    A hotel that is already on another card comes last: three cards should be three choices.
    """
    taken = list(taken)
    hotels = {p.stay.name for p in taken}
    left = [p for p in pairs if p not in taken and not (p.flight and p.flight.tiring)]
    if not left:
        return None

    def rank(pair: Pair) -> tuple[tuple[bool, int], bool]:
        return standard(kind, pair, brief), pair.stay.name not in hotels

    top = max(map(rank, left))
    equal = [p for p in left if rank(p) == top]
    if kind != "comfortable":
        return min(equal, key=lambda p: p.total)
    full = Decimal(brief.total_budget() or 2 * min(p.total for p in left))
    affordable = [p for p in equal if p.total <= full]
    if not affordable:
        return min(equal, key=lambda p: p.total)
    # More money has to buy something: a tenth of the budget is worth a 0.12 better rating.
    return max(affordable, key=lambda p: (comfort(p.stay) - 1.2 * float(p.total / full), -p.total))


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


def is_close(metres: int | None, walk: int) -> bool:
    return metres is not None and metres <= walk


def returns_elsewhere(flight: FlightOffer) -> bool:
    """Home to another airport than they left from: a car left there would be a problem."""
    return bool(flight.inbound) and (
        flight.outbound[0].from_airport != flight.inbound[-1].to_airport
    )


def _is_rated(stay: StayOffer, rating: float) -> bool:
    return (stay.rating or 0) >= rating and (stay.reviews or 0) >= MIN_REVIEWS


def _has_good_stay(pair: Pair) -> bool:
    return _is_rated(pair.stay, GOOD_RATING) and not is_shared(pair.stay)


def _has_great_stay(pair: Pair) -> bool:
    return _is_rated(pair.stay, GREAT_RATING) and not is_shared(pair.stay)


def _has_high_standard(pair: Pair) -> bool:
    return (pair.stay.stars or 0) >= 4 or _is_rated(pair.stay, TOP_RATING)


def _has_same_airport(pair: Pair) -> bool:
    return pair.flight is None or not returns_elsewhere(pair.flight)


def _has_direct_flight(pair: Pair) -> bool:
    return pair.flight is None or is_direct(pair.flight)


def has_easy_flight(pair: Pair) -> bool:
    """At most one stop with a safe wait, no leaving at dawn and no landing at night."""
    if pair.flight is None:
        return True
    legs = [leg for leg in (pair.flight.outbound, pair.flight.inbound) if leg]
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
    return _unique_by_id(picked)


def _short_stays(
    stays: list[StayOffer], best: Dates, suggestions: dict[str, Pair], brief: TripBrief
) -> list[StayOffer]:
    same_dates = [s for s in stays if (s.check_in, s.check_out) == best]
    pairs = [Pair(None, s) for s in same_dates]
    picked = [p.stay for p in suggestions.values()]
    picked += same_dates[:3]
    picked += good_stays(same_dates)[:4]
    close = [p.stay for p in pairs if all(NEAR[near_wish(n)](p) for n in brief.near)]
    picked += good_stays(close)[:4] if brief.near else []
    picked += [p.stay for p in pairs if _has_great_stay(p) and _has_high_standard(p)][:3]
    picked += cheapest_stays(stays).values()
    picked += cheapest_stays(good_stays(stays)).values()
    return _unique_by_id(picked)


def cheapest_stays(stays: Iterable[StayOffer]) -> dict[Dates, StayOffer]:
    found: dict[Dates, StayOffer] = {}
    for stay in sorted(stays, key=lambda s: s.total_price):
        found.setdefault((stay.check_in, stay.check_out), stay)
    return found


def good_stays(stays: Iterable[StayOffer]) -> list[StayOffer]:
    """Those good enough for the sensible variant."""
    return [s for s in stays if _has_good_stay(Pair(None, s))]


def _unique_by_id[T: (FlightOffer, StayOffer)](offers: list[T]) -> list[T]:
    return sorted({o.id: o for o in offers}.values(), key=lambda o: o.total_price)


NEAR: dict[str, Callable[[Pair], bool]] = {
    near_wish("beach"): lambda pair: is_close(pair.stay.beach_m, BEACH_WALK),
    near_wish("centre"): lambda pair: is_close(pair.stay.centre_m, CENTRE_WALK),
}

WISHES: dict[str, dict[str, Callable[[Pair], bool]]] = {
    "sensible": {
        "stay rated 8.0 or more": _has_good_stay,
        "easy flight hours": has_easy_flight,
        "home to the same airport": _has_same_airport,
    },
    "comfortable": {
        "stay rated 8.5 or more": _has_great_stay,
        "direct flight": _has_direct_flight,
        "easy flight hours": has_easy_flight,
        "home to the same airport": _has_same_airport,
        "4 stars or a rating of 9": _has_high_standard,
    },
}
