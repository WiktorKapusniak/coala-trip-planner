"""What would bring down the cost of a trip: another time, an airport nearby, a shorter trip.

Plain code, no language model. Every change is priced in the same way as the trip it changes, from
the same sources, so that the difference means something. Kiwi blocks an address that asks a lot,
so one question covers half a year and another one all airports around home. Google is not asked.
"""

import asyncio
import logging
from collections.abc import Awaitable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import partial
from itertools import pairwise
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.agent.explorer import RATING, typical
from app.agent.finder import Dates, Report, without_tiring
from app.agent.hire import find_hires
from app.agent.period import weekend_starts
from app.agent.road import find_road, rides_on
from app.agent.route import nights_of, pick_rides, ride_days
from app.agent.route_finder import dates_from, find_rides, find_way, route_flights
from app.agent.school import lessons_lost, may_be_winter_break
from app.agent.state import BriefChanges, Stop, TripBrief, with_nights
from app.search.engine import NearbyFare, SearchEngine
from app.search.providers.base import ProviderError
from app.search.schemas import (
    USUAL_PRICE,
    FlightOffer,
    HireOffer,
    RideOffer,
    RoadOffer,
    StayOffer,
)
from app.search.tickets import pair_tickets

Kind = Literal["when", "airport", "shorter"]
KINDS: tuple[Kind, ...] = ("when", "airport", "shorter")

# How far another time may be from theirs, and how soon somebody can still leave.
REACH = timedelta(days=90)
SOONEST = timedelta(days=7)
# Closer than this it is the same time, and the ordinary search looks at the days around as well.
ANOTHER_TIME = timedelta(days=5)
# Different months, because the cheapest flight often comes with a dear month for hotels.
TIMES = 2
# The same day of the week, for those who go by car and need only a stay.
FOUR_WEEKS = timedelta(days=28)
# A quarter of the nights goes, and a trip of three nights stays as it is.
SHORTER = 4
# A smaller difference is not worth a change of the plans.
WORTH = Decimal(100)
WORTH_PART = Decimal("0.03")
# One slow change must not hold back the others.
PATIENCE = 45

log = logging.getLogger(__name__)


class Saving(BaseModel):
    """One change of the trip, or a few at once, with a rough cost for the whole group."""

    number: str = ""
    kinds: list[Kind]
    saved: Decimal
    total_price: Decimal
    flight_price: Decimal | None
    stay_price: Decimal
    over_budget: Decimal | None = None
    departure: date
    back: date
    # Only for a trip through several places: all that are left.
    route: list[Stop] = []
    left_out: str | None = None
    # Only for another airport: its town in Polish, the code and how far it is from home.
    city: str | None = None
    airport: str | None = None
    km: int | None = None
    # A new ride has no price anywhere, so the total holds a guess of it.
    guessed_ride: str | None = None
    # Days of lessons that the children miss, and whether it may be their winter break instead.
    lessons_lost: int = 0
    winter_break: bool = False


class Savings(BaseModel):
    """What the screen shows: the trip as it is now and the changes that make it cheaper."""

    people: int
    budget: int | None
    departure: date
    back: date
    total_price: Decimal
    cards: list[Saving]
    # Changes that were checked and give nothing, and those that could not be checked.
    useless: list[Kind] = []
    unknown: list[Kind] = []
    checked_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


@dataclass(frozen=True)
class Priced:
    """A trip on exact days with everything it needs."""

    trip: TripBrief
    flight: FlightOffer | None
    stays: tuple[StayOffer, ...]
    rides: tuple[RideOffer, ...]
    road: RoadOffer | None = None
    hire: HireOffer | None = None

    @property
    def stay_price(self) -> Decimal:
        return sum((stay.total_price for stay in self.stays), Decimal())

    @property
    def total(self) -> Decimal:
        ways = [offer for offer in (self.flight, self.road, self.hire, *self.rides) if offer]
        return self.stay_price + sum((offer.total_price for offer in ways), Decimal())


@dataclass(frozen=True)
class Change:
    kinds: tuple[Kind, ...]
    priced: Priced
    left_out: str | None = None
    city: str | None = None
    fare: NearbyFare | None = None


async def find_savings(
    engine: SearchEngine, trip: TripBrief, report: Report, skip: str | None = None
) -> Savings:
    """`trip` has exact days. `skip` is the stop that the user would miss the least.

    Raises ProviderError when the trip itself cannot be priced.
    """
    search = _Search(engine, trip.model_copy(update={"period": None}), trip.period)
    report("Sprawdzam inny termin, inne lotnisko i krótszą podróż")
    if not await search.start():
        raise ProviderError("Nie da się teraz wycenić tej podróży")
    ways = {
        "when": search.other_times,
        "airport": search.other_airport,
        "shorter": partial(search.shorter, skip),
    }
    # The stays of the trip as it is take the longest, so the changes do not wait for them.
    now, *found = await asyncio.gather(
        search.now, *(_in_time(ways[kind]()) for kind in search.kinds)
    )
    if now is None:
        raise ProviderError("Nie da się teraz wycenić noclegów na tej trasie")
    answers = dict(zip(search.kinds, found, strict=True))
    best = {kind: found for kind, changes in answers.items() if (found := _best(now, changes))}
    budget, now_lost = trip.total_budget(), _lessons(now.trip)
    cards = [_saving(now, change, budget) for change in best.values()]
    if budget and len(best) > 1 and all(card.over_budget for card in cards):
        report("Liczę te zmiany razem")
        together = await _in_time(search.together(best))
        for change in _comparable(now, together):
            card = _saving(now, change, budget)
            if card.saved >= max(c.saved for c in cards) + WORTH:
                cards.append(card)
    # The cheapest days are often in school time. A family sees them next to those in the holidays.
    # Added last, so that cheap school days do not hide what the other changes give together.
    cheapest = max(_worth(now, answers.get("when")), key=partial(_saved, now), default=None)
    if cheapest and cheapest is not best["when"]:
        cards.append(_saving(now, cheapest, budget))
    return Savings(
        people=trip.adults + len(trip.children_ages),
        budget=budget,
        departure=trip.departure_date,
        back=trip.return_date,
        total_price=now.total,
        # The first card has the main button, so time out of school is not there when others are.
        cards=sorted(cards, key=lambda card: (card.lessons_lost > now_lost, -card.saved)),
        useless=[k for k, found in answers.items() if found is not None and k not in best],
        unknown=[k for k, found in answers.items() if found is None],
    )


async def _in_time(changes: Awaitable[list[Change]]) -> list[Change] | None:
    """None when the sources did not answer, which is not the same as no cheaper trip."""
    try:
        return await asyncio.wait_for(changes, PATIENCE)
    except (ProviderError, TimeoutError) as error:
        log.warning("A cheaper trip could not be checked: %r", error)
        return None


@dataclass
class _Search:
    engine: SearchEngine
    trip: TripBrief
    period: Any
    # The trip as it is now, filled by start().
    now: asyncio.Task[Priced | None] | None = None
    rides: list[RideOffer] = field(default_factory=list)
    home: str = ""
    # Most changes leave some towns on the same days, and one answer about them is enough.
    beds: dict[tuple[str, Dates], asyncio.Task[StayOffer | None]] = field(default_factory=dict)

    async def start(self) -> bool:
        """Finds the flight and the rides of the trip as it is, and goes on with its price, by the
        same measure as the changes. False when there is nothing to compare with."""
        if self.trip.route:
            _, legs, _ = await find_way(self.engine, self.trip, quick=True)
            if not all(legs):
                return False
            self.rides = pick_rides("sensible", legs, self.trip)
        self._prepare_beds(self.trip, self.rides)
        homes = {"plane": self.trip.origins, "own": [""]}.get(
            self.trip.transport, self.trip.origins[:1]
        )
        found = await asyncio.gather(
            *(self._flight(self._from(home)) for home in homes), return_exceptions=True
        )
        flights = {}
        for home, flight in zip(homes, found, strict=True):
            if isinstance(flight, BaseException):
                if not isinstance(flight, ProviderError):
                    raise flight
                if len(homes) == 1:
                    raise flight
            elif flight or self.trip.transport != "plane":
                flights[home] = flight
        if not flights:
            return False
        self.home = min(flights, key=lambda h: flights[h].total_price if flights[h] else 0)
        price = self._price(self._from(self.home), self.rides, flights[self.home])
        self.now = asyncio.create_task(price)
        return True

    async def other_times(self) -> list[Change]:
        """The cheapest days of two other months, up to three months sooner or later."""
        start = self.trip.departure_date
        first, last = max(start - REACH, date.today() + SOONEST), start + REACH
        flights: dict[date, FlightOffer | None] = {}
        if self.trip.transport == "plane":
            query = self._from(self.home).flight_query()
            weekend = self.period and self.period.weekend
            query = query.model_copy(
                update={
                    "flex_days": REACH.days,
                    "earliest": first,
                    "latest": last + timedelta(days=self._nights),
                    "start_weekdays": weekend_starts(self._nights) if weekend else [],
                }
            )
            by_month: dict[tuple[int, int, bool], FlightOffer] = {}
            for flight in sorted(await self.engine.fares(query), key=lambda f: f.total_price):
                day = _leaves(flight)
                if self._is_another_time(day):
                    # The holidays may hold only a few days of a month, so they count apart.
                    key = day.year, day.month, self._takes_lessons(day)
                    by_month.setdefault(key, flight)
            options = list(by_month.values())
            # Only a few times are priced, so the cheapest one in the holidays goes first.
            free = next((f for f in options if not self._takes_lessons(_leaves(f))), None)
            options.sort(key=lambda f: f is not free)
            flights = {_leaves(flight): flight for flight in options}
        else:
            days = [start - FOUR_WEEKS, start + FOUR_WEEKS]
            flights = {d: None for d in days if d >= first and self._is_another_time(d)}
        found = await asyncio.gather(
            *(self._on(day, flight) for day, flight in list(flights.items())[:TIMES])
        )
        if found and not any(found):
            raise ProviderError("Brak lotów albo noclegów w innym terminie")
        return [Change(("when",), priced) for priced in found if priced]

    def _takes_lessons(self, day: date) -> bool:
        """More of them than the trip as it is."""
        lost = lessons_lost(day, day + timedelta(days=self._nights), self.trip.children_ages)
        return lost > _lessons(self.trip)

    async def other_airport(self) -> list[Change]:
        """The same days from the town around home with the cheapest flights."""
        trip, homes = self._from(self.home), [self.home, *self.trip.origins]
        query = trip.flight_query()
        if trip.route and trip.route[0].city != trip.route[-1].city:
            back = {
                "origins": [trip.route[-1].city],
                "destination": self.home,
                "departure_date": trip.return_date,
                "return_date": None,
            }
            there, home = await asyncio.gather(
                self.engine.fares_nearby(query.model_copy(update={"return_date": None}), homes),
                self.engine.fares_nearby(query.model_copy(update=back), homes, back=True),
            )
            fares = [
                replace(a, flight=pair_tickets(a.flight, b.flight))
                for a in there
                for b in home
                if a.city == b.city
                and a.flight.outbound[-1].arrival < b.flight.outbound[0].departure
            ]
        else:
            fares = await self.engine.fares_nearby(query, homes)
        if not fares:
            return []
        best = min(fares, key=lambda f: f.flight.total_price + self._way_to(f))
        city = await self._polish(best)
        priced = await self._price(self._from(city), self.rides, best.flight)
        if priced is None:
            raise ProviderError("Brak noclegów na dni lotów z innego lotniska")
        return [Change(("airport",), priced, city=city, fare=best)]

    async def shorter(self, skip: str | None) -> list[Change]:
        """The same start without one stop, or with fewer nights when none can be left out."""
        route, cut, left_out = self.trip.route, 0, None
        if (index := await self._least_needed(skip)) is not None:
            left_out, cut = route[index].city, route[index].nights
            route = [stop for i, stop in enumerate(route) if i != index]
            # How they wanted to get there may make no sense from another town.
            if index < len(route):
                route[index] = route[index].model_copy(update={"by": None})
        else:
            cut = self._cut
            route = with_nights(route, self._nights - cut) if route else []
        changes = {"return_date": self.trip.return_date - timedelta(days=cut)}
        if route:
            changes |= {"route": route, "destination": route[0].city}
        trip = self._from(self.home).model_copy(update=changes)
        if not route:
            self._prepare_beds(trip, [])
        flight, rides = await asyncio.gather(self._flight(trip), self._rides(trip))
        priced = await self._price(trip, rides, flight) if rides is not None else None
        if priced is None:
            raise ProviderError("Brak lotów, noclegów albo przejazdu w krótszej podróży")
        return [Change(("shorter",), priced, left_out=left_out)]

    async def together(self, best: dict[Kind, Change]) -> list[Change]:
        """All the changes that help, at once. Its flights are asked about, not added up."""
        trip, rides, city, fare = self._from(self.home), self.rides, None, None
        if shorter := best.get("shorter"):
            trip, rides = shorter.priced.trip, shorter.priced.rides
        if airport := best.get("airport"):
            city, fare = airport.city, airport.fare
            trip = trip.model_copy(update={"origins": [city]})
        if when := best.get("when"):
            nights = trip.return_date - trip.departure_date
            start = when.priced.trip.departure_date
            days = {"departure_date": start, "return_date": start + nights}
            trip = trip.model_copy(update=days)
        priced = await self._price(trip, rides, await self._flight(trip))
        if priced is None:
            return []
        left_out = shorter.left_out if shorter else None
        return [Change(tuple(k for k in KINDS if k in best), priced, left_out, city, fare)]

    @property
    def kinds(self) -> list[Kind]:
        """The changes that make sense: no airport by car, and a weekend does not get shorter."""
        plane = self.trip.transport == "plane"
        long = len(self.trip.route) > 2 or self._cut
        return [k for k in KINDS if (k != "airport" or plane) and (k != "shorter" or long)]

    @property
    def _cut(self) -> int:
        """How many nights go when no stop does."""
        cut = round(self._nights / SHORTER)
        return cut if self._nights - cut >= max(2, len(self.trip.route)) else 0

    @property
    def _nights(self) -> int:
        return (self.trip.return_date - self.trip.departure_date).days

    def _from(self, home: str) -> TripBrief:
        return self.trip.model_copy(update={"origins": [home] if home else []})

    def _is_another_time(self, day: date) -> bool:
        if self.period and self.period.holds(day, day + timedelta(days=self._nights)):
            return False
        return abs(day - self.trip.departure_date) >= ANOTHER_TIME

    async def _on(self, start: date, flight: FlightOffer | None) -> Priced | None:
        """The same trip from another day. Kiwi counts the nights from landing, so after a night
        in the plane its trip is a day longer, and then these days get their own question."""
        end = start + timedelta(days=self._nights)
        days = {"departure_date": start, "return_date": end}
        trip = self._from(self.home).model_copy(update=days)
        if self.trip.transport == "plane":
            fits = flight and flight.inbound and flight.inbound[0].departure.date() == end
            if trip.route or not fits:
                flight = await self._flight(trip)
        return await self._price(trip, self.rides, flight)

    async def _flight(self, trip: TripBrief) -> FlightOffer | None:
        """The cheapest one that the note agrees to. None by car, and when nothing flies."""
        if trip.transport != "plane":
            return None
        if trip.route:
            flights, _, _ = await route_flights(self.engine, trip, compare=False, rescue=False)
        else:
            flights = (await self.engine.flights(trip.flight_query(), compare=False)).offers
            if flights and not trip.accept_tiring:
                flights, _ = without_tiring(flights)
        return min(flights, key=lambda f: f.total_price, default=None)

    async def _price(
        self, trip: TripBrief, rides: Sequence[RideOffer], flight: FlightOffer | None
    ) -> Priced | None:
        """Adds a typical stay in every town. The rides cost what they do now, also on other days:
        asking about each of them again would double the questions."""
        if flight is None and trip.transport == "plane":
            return None
        start, stops = trip.departure_date, _stops(trip)
        rides = [
            _moved(ride, day) for ride, day in zip(rides, ride_days(stops, start), strict=True)
        ]
        blocks = nights_of(stops, start, flight.dates[0] if flight else start, rides)
        if blocks is None:
            return None
        (road, _), (hires, _), *stays = await asyncio.gather(
            find_road(self.engine, trip),
            find_hires(self.engine, trip, [flight] if flight else []),
            *(self._bed(trip, s.city, dates) for s, dates in zip(stops, blocks, strict=True)),
        )
        if not all(stays):
            return None
        hire = hires[0] if hires else None
        return Priced(trip, flight, tuple(stays), tuple(rides), road, hire)

    def _prepare_beds(self, trip: TripBrief, rides: Sequence[RideOffer]) -> None:
        """Asks about the stays before the flight is known: Trivago needs eight seconds, and most
        flights land on the day they leave."""
        start, stops = trip.departure_date, _stops(trip)
        for stop, dates in zip(stops, nights_of(stops, start, start, rides) or [], strict=False):
            self._ask_bed(trip, stop.city, dates)

    async def _bed(self, trip: TripBrief, city: str, dates: Dates) -> StayOffer | None:
        # One change that gives up must not take the answer away from the others.
        return await asyncio.shield(self._ask_bed(trip, city, dates))

    def _ask_bed(self, trip: TripBrief, city: str, dates: Dates) -> asyncio.Task[StayOffer | None]:
        async def ask() -> StayOffer | None:
            query = trip.model_copy(update={"destination": city}).stay_query(*dates, RATING)
            return typical((await self.engine.stays(query)).offers)

        key = city, dates
        if key not in self.beds:
            self.beds[key] = asyncio.create_task(ask())
        return self.beds[key]

    async def _rides(self, trip: TripBrief) -> list[RideOffer] | None:
        """The rides they have now, and a question only about two towns that are new neighbours."""
        if (trip.by_road or trip.rents_car) and trip.route:
            road, _ = await find_road(self.engine, trip)
            if road:
                return [ride for [ride] in rides_on(road)]
        known = {(ride.start, ride.end): ride for ride in self.rides}
        rides = []
        days = ride_days(trip.route, trip.departure_date)
        for (a, b), day in zip(pairwise(trip.route), days, strict=True):
            ride = known.get((a.city, b.city))
            if ride is None:
                leaving = day - timedelta(days=a.nights)
                part = {"route": [a, b], "destination": a.city} | dates_from(leaving, [a, b])
                leg = trip.model_copy(update=part)
                legs, _ = await find_rides(self.engine, leg, quick=True)
                if not all(legs):
                    return None
                [ride] = pick_rides("sensible", legs, leg)
            rides.append(ride)
        return rides

    async def _least_needed(self, skip: str | None) -> int | None:
        """The stop that the model named, or the one between the first and the last with the
        dearest stay: people often come for the town where they land. None when there is no such
        stop: in Vienna - Pula - Vienna the one in the middle is what the trip is for."""
        cities = [stop.city for stop in self.trip.route]
        if len(cities) < 3:
            return None
        for index, city in enumerate(cities):
            if skip and skip.casefold() in (city.casefold(), city.split(",")[0].casefold()):
                return index
        now = await self.now
        prices = {i: stay.total_price for i, stay in enumerate(now.stays)} if now else {}
        between = [i for i in range(1, len(cities) - 1) if cities[i - 1] != cities[i + 1]]
        return max(between, key=lambda i: prices.get(i, 0), default=None)

    def _way_to(self, fare: NearbyFare) -> Decimal:
        """About what the way to that airport and back costs. It only says if it is worth it."""
        return _cost_of_way(fare, self.trip.adults + len(self.trip.children_ages))

    async def _polish(self, fare: NearbyFare) -> str:
        """The name for the trip note: the town, or the code when the name is not known."""
        try:
            name = await self.engine.polish_name(fare.city, fare.country)
        except ProviderError:
            return fare.airport
        return name.split(",")[0]


def _stops(trip: TripBrief) -> Sequence[Stop]:
    nights = (trip.return_date - trip.departure_date).days
    return trip.route or [Stop.model_construct(city=trip.destination, nights=nights, by=None)]


def _best(now: Priced, changes: Iterable[Change] | None) -> Change | None:
    """The change that saves the most, if it is worth the trouble. A family gets one that takes no
    more lessons than now, when there is one."""
    worth = _worth(now, changes)
    free = [c for c in worth if _lessons(c.priced.trip) <= _lessons(now.trip)]
    return max(free or worth, key=partial(_saved, now), default=None)


def _worth(now: Priced, changes: Iterable[Change] | None) -> list[Change]:
    least = max(WORTH, now.total * WORTH_PART)
    return [c for c in _comparable(now, changes) if _saved(now, c) >= least]


def _saved(now: Priced, change: Change) -> Decimal:
    people = now.trip.adults + len(now.trip.children_ages)
    way = _cost_of_way(change.fare, people) if change.fare else 0
    return now.total - _total(now, change.priced)[0] - way


def _leaves(flight: FlightOffer) -> date:
    return flight.outbound[0].departure.date()


def _lessons(trip: TripBrief) -> int:
    return lessons_lost(trip.departure_date, trip.return_date, trip.children_ages)


def _comparable(now: Priced, changes: Iterable[Change] | None) -> list[Change]:
    """A sum without the way by car or without a hired one says nothing next to one that has it."""

    def parts(priced: Priced) -> tuple[bool, bool]:
        return priced.road is not None, priced.hire is not None

    return [c for c in changes or [] if parts(c.priced) == parts(now)]


def _cost_of_way(fare: NearbyFare, people: int) -> Decimal:
    return 2 * fare.km * USUAL_PRICE["bus"] * people


def _total(now: Priced, other: Priced) -> tuple[Decimal, str | None]:
    """The sum, and the new ride in it that has only a guessed price. The rides that have no price
    now either are left out of both sums."""
    known = {(ride.start, ride.end) for ride in now.rides}
    new = [r for r in other.rides if not r.price_known and (r.start, r.end) not in known]
    names = [f"{r.start.split(',')[0]} – {r.end.split(',')[0]}" for r in new]
    return other.total + sum((r.likely_price for r in new), Decimal()), ", ".join(names) or None


def _saving(now: Priced, change: Change, budget: int | None) -> Saving:
    priced, fare = change.priced, change.fare
    total, guessed = _total(now, priced)
    return Saving(
        kinds=list(change.kinds),
        saved=now.total - total,
        total_price=total,
        flight_price=priced.flight.total_price if priced.flight else None,
        stay_price=priced.stay_price,
        over_budget=total - budget if budget and total > budget else None,
        departure=priced.trip.departure_date,
        back=priced.trip.return_date,
        route=priced.trip.route,
        left_out=change.left_out,
        city=change.city,
        airport=fare.airport if fare else None,
        km=fare.km if fare else None,
        guessed_ride=guessed,
        lessons_lost=_lessons(priced.trip),
        winter_break=may_be_winter_break(priced.trip.departure_date, priced.trip.return_date),
    )


def _moved(ride: RideOffer, day: date) -> RideOffer:
    shift = day - ride.day
    hours = {"departure": ride.departure, "arrival": ride.arrival}
    return ride.model_copy(
        update={"day": day} | {name: at + shift for name, at in hours.items() if at}
    )


def with_saving(brief: TripBrief, saving: Saving) -> TripBrief:
    """The note after the user has pressed the button of a change."""
    changes = BriefChanges(route=saving.route or None)
    if "when" in saving.kinds or brief.period is None:
        # The card showed these days, so choosing it means agreeing to them.
        brief = brief.model_copy(update={"period": None, "nights": None, "flex_days": 0})
        changes.departure_date, changes.return_date = saving.departure, saving.back
    else:
        changes.nights = (saving.back - saving.departure).days
    if saving.city:
        changes.origins = [saving.city]
    return brief.updated(changes)
