"""A trip through several places: which days belong to which stop, which ride to take between them
and how to put flights, stays and rides together. Plain code that asks no source."""

from collections.abc import Callable, Iterable, Sequence
from datetime import date, time, timedelta
from decimal import Decimal
from itertools import pairwise, permutations

from app.agent.finder import (
    Dates,
    Pair,
    comfort,
    good_stays,
    has_great_stay,
    has_high_standard,
    is_close_to_wishes,
    is_easy,
    returns_elsewhere,
)
from app.agent.state import Stop, TripBrief
from app.search.airports import distance_km
from app.search.engine import is_direct
from app.search.providers.beaches import Point
from app.search.schemas import FlightOffer, RideMode, RideOffer, StayOffer

KINDS = ("cheapest", "sensible", "comfortable")
# How much one person would pay to be there an hour sooner, in PLN.
HOUR = {"cheapest": 10, "sensible": 40, "comfortable": 90}
# A night on board saves a bed and the time spent asleep.
ASLEEP = 9
BED = 120
EARLY, LATE = time(6, 30), time(23)
# For one person: getting up at night or coming to a closed town, and a night in a bus seat.
BAD_HOUR = 100
NIGHT_IN_A_SEAT = 200
# Too long for a day between two places, when anything else is there.
LONG_DAY = 9 * 60
# Such a route is not worth showing. Between the two the card has a warning.
TOO_LONG_DAY = 10 * 60
TOO_LONG = 150
# A better order has to save at least this part of the way.
DETOUR = 1.2


def total_nights(route: Sequence[Stop]) -> int:
    return sum(stop.nights for stop in route)


def ride_days(route: Sequence[Stop], start: date) -> list[date]:
    """The day of each move. `start` is the day they leave home."""
    days, day = [], start
    for stop in route[:-1]:
        day += timedelta(days=stop.nights)
        days.append(day)
    return days


def nights_of(
    route: Sequence[Stop], start: date, landing: date, rides: Sequence[RideOffer]
) -> list[Dates] | None:
    """The nights in each place, or None when the way there takes all of them.

    Flying overnight and sleeping on a ferry both shorten the stay that comes next, so the days of
    the other stops never move.
    """
    ends = [*ride_days(route, start), start + timedelta(days=total_nights(route))]
    starts = [landing, *(r.day + timedelta(days=r.nights) for r in rides)]
    nights = list(zip(starts, ends, strict=True))
    return nights if all(first < last for first, last in nights) else None


def allowed_modes(brief: TripBrief) -> set[RideMode]:
    if brief.by_road or brief.rents_car:
        return {"car"}
    if brief.ride_modes:
        return set(brief.ride_modes)
    return {"car"} if brief.transport == "own" else {"plane", "train", "bus", "ferry"}


def usable_rides(rides: Iterable[RideOffer], stop: Stop, brief: TripBrief) -> list[RideOffer]:
    """The ways to a stop that the user agrees to. When nothing like that goes there, all of them:
    a route with a gap would be worse than a bus nobody asked for."""
    rides = [r for r in rides if r.nights < stop.nights]
    if stop.by and (wanted := [r for r in rides if r.mode == stop.by]):
        return wanted
    modes = allowed_modes(brief)
    agreed = [r for r in rides if r.mode in modes]
    return agreed or [r for r in rides if r.mode != "car"] or rides


def pick_rides(kind: str, legs: Sequence[Sequence[RideOffer]], brief: TripBrief) -> list[RideOffer]:
    """The best ride on each leg for this variant: cheap, or worth its price, or quick."""
    options = zip(legs, brief.route[1:], strict=True)
    return [
        min(usable_rides(rides, stop, brief), key=lambda r: _burden(kind, r))
        for rides, stop in options
    ]


def _burden(kind: str, ride: RideOffer) -> Decimal:
    """What the ride costs one person when the time and the trouble cost money too."""
    price = ride.likely_price / ride.people
    minutes, trouble = ride.minutes, 0
    if ride.nights:
        minutes = max(60, minutes - ASLEEP * 60 * ride.nights)
        trouble += NIGHT_IN_A_SEAT if ride.mode == "bus" else -BED
    elif minutes > LONG_DAY:
        trouble += TOO_LONG
    if ride.departure and ride.departure.time() < EARLY:
        trouble += BAD_HOUR
    if ride.arrival and not time(5) <= ride.arrival.time() <= LATE:
        trouble += BAD_HOUR
    return price + trouble + Decimal(HOUR[kind] * minutes) / 60


def shorter_order(
    points: Sequence[Point],
    home: Point | None = None,
    first: int | None = None,
    last: int | None = None,
) -> tuple[list[int], int] | None:
    """A better order of the stops and the kilometres it saves, or None when this one is fine.

    With a home the way there and back counts too, so a loop by car does not end far from it.
    `first` and `last` are the stops that the user wants there, whatever it costs. Without them the
    ends change only when a better order of the middle is not enough.
    """
    size = range(len(points))
    pinned = first is not None or last is not None
    if not (2 if pinned else 3) <= len(points) <= 7:
        return None

    def length(order: Sequence[int]) -> float:
        way = [points[number] for number in order]
        return sum(distance_km(a, b) for a, b in pairwise([home, *way, home] if home else way))

    def fits(order: Sequence[int]) -> bool:
        return first in (None, order[0]) and last in (None, order[-1])

    allowed = [order for order in permutations(size) if fits(order)]
    if not allowed:
        return None
    mine = length(size)
    best = min(allowed, key=length)
    if fits(size) and mine < length(best) * DETOUR:
        return None
    # Those who wrote the route may have had a reason for the other end as well.
    same_ends = [order for order in allowed if (order[0], order[-1]) == (0, size[-1])]
    if same_ends and length(closest := min(same_ends, key=length)) < length(best) * DETOUR:
        best = closest
    elif not pinned and best[0] > best[-1]:
        # The same way back to front is as short, so keep the one closer to what was asked for.
        best = best[::-1]
    return list(best), round(mine - length(best))


def route_pairs(
    flights: Iterable[FlightOffer],
    stays: Iterable[StayOffer],
    rides: Iterable[RideOffer],
    brief: TripBrief,
) -> list[Pair]:
    """Whole routes worth comparing. All combinations would be millions, so each part offers only
    those that could win: the cheapest, the good ones and the most comfortable ones."""
    route, start, end = brief.route, brief.departure_date, brief.return_date
    by_day: dict[tuple[str, str, date], list[RideOffer]] = {}
    for ride in rides:
        by_day.setdefault((ride.start, ride.end, ride.day), []).append(ride)
    legs = [
        by_day.get((a.city, b.city, day), [])
        for (a, b), day in zip(pairwise(route), ride_days(route, start), strict=True)
    ]
    if not all(legs):
        return []
    ways = {tuple(r.id for r in picked): picked for picked in _ways(legs, brief)}
    beds: dict[tuple[str, date, date], list[StayOffer]] = {}
    for stay in stays:
        beds.setdefault((stay.city or "", stay.check_in, stay.check_out), []).append(stay)
    pairs: dict[tuple[object, ...], Pair] = {}
    by_plane = brief.transport == "plane"
    for flight in best_flights(f for f in flights if f.dates[1] == end) if by_plane else [None]:
        landing = flight.dates[0] if flight else start
        for picked in ways.values():
            nights = nights_of(route, start, landing, picked)
            if nights is None:
                continue
            options = [
                beds.get((stop.city, *dates), []) for stop, dates in zip(route, nights, strict=True)
            ]
            if not all(options):
                continue
            for level in _levels(brief):
                first, *more = [level(found) for found in options]
                pair = Pair(flight, first, more=tuple(more), rides=tuple(picked))
                key = (flight and flight.id, *(o.id for o in (*pair.stays, *pair.rides)))
                pairs[key] = pair
    return list(pairs.values())


def _ways(legs: list[list[RideOffer]], brief: TripBrief) -> list[list[RideOffer]]:
    """Three sets of rides, and the same without nights on board. A night on a ferry changes the
    dates of the next stay, and that town may have no beds then."""
    found = [pick_rides(kind, legs, brief) for kind in KINDS]
    if any(ride.nights for ways in found for ride in ways):
        by_day = [[r for r in leg if not r.nights] or leg for leg in legs]
        found += [pick_rides(kind, by_day, brief) for kind in KINDS]
    return found


def best_flights(flights: Iterable[FlightOffer]) -> list[FlightOffer]:
    """The cheapest one of each kind that some variant may need."""
    by_price = sorted(flights, key=lambda f: f.total_price)
    kinds: list[Callable[[FlightOffer], bool]] = [
        lambda f: True,
        lambda f: not f.tiring,
        is_easy,
        is_direct,
        lambda f: is_direct(f) and is_easy(f),
        lambda f: is_easy(f) and not returns_elsewhere(f),
        lambda f: is_direct(f) and is_easy(f) and not returns_elsewhere(f),
    ]
    picked = [next(filter(kind, by_price), None) for kind in kinds]
    return list({f.id: f for f in picked if f}.values())


def _levels(brief: TripBrief) -> list[Callable[[list[StayOffer]], StayOffer]]:
    """Ways to pick one bed out of those in a town. Prices of the towns add up, so the best choice
    for the route is the best choice in each of them."""
    # The same weight of money as when the comfortable variant is chosen, see best_left.
    full = Decimal(brief.total_budget() or 8000)
    count = len(brief.route)

    def cheapest(stays: list[StayOffer]) -> StayOffer:
        return min(stays, key=lambda s: s.total_price)

    def nicest(stays: list[StayOffer]) -> StayOffer:
        return max(stays, key=lambda s: comfort(s) / count - 3 * float(s.total_price / full))

    def great(stays: list[StayOffer]) -> list[StayOffer]:
        return [s for s in stays if has_great_stay(Pair(None, s))]

    def top(stays: list[StayOffer]) -> list[StayOffer]:
        return [s for s in great(stays) if has_high_standard(Pair(None, s))]

    def close(stays: list[StayOffer]) -> list[StayOffer]:
        return [s for s in stays if is_close_to_wishes(s, brief.near)] or stays

    if brief.transport == "camper":

        def full(stays: list[StayOffer]) -> list[StayOffer]:
            return [s for s in stays if not s.stopover] or stays

        return [
            cheapest,
            lambda stays: cheapest(full(stays)),
            lambda stays: cheapest([s for s in full(stays) if (s.stars or 0) >= 4] or full(stays)),
        ]
    return [
        cheapest,
        lambda stays: cheapest(good_stays(stays) or stays),
        lambda stays: cheapest(good_stays(close(stays)) or good_stays(stays) or stays),
        lambda stays: nicest(great(close(stays)) or great(stays) or good_stays(stays) or stays),
        lambda stays: nicest(top(close(stays)) or top(stays) or great(stays) or stays),
        lambda stays: cheapest(top(stays) or great(stays) or good_stays(stays) or stays),
    ]
