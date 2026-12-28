import asyncio
import logging
import re
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from math import cos, radians
from urllib.parse import quote, urlencode

from app.search.airports import airports_of, distance_km, km_to, located
from app.search.places import Place, PlaceResolver, country_key
from app.search.providers.base import ProviderError
from app.search.providers.beaches import Beaches, Point, distance, nearest
from app.search.providers.campsites import Campsites
from app.search.providers.car_rental_brain import CarRentalBrain
from app.search.providers.kiwi import KiwiFlights, around
from app.search.providers.serpapi import SerpApiFlights, only_low_cost
from app.search.providers.sights import Sight, Sights
from app.search.providers.skiplagged import SkiplaggedFlights
from app.search.providers.trivago import TrivagoStays
from app.search.rides import RideSearch
from app.search.roads import RoadSearch
from app.search.schemas import (
    CityFlight,
    FlightOffer,
    FlightQuery,
    FlightResults,
    HireOffer,
    HireQuery,
    PriceSource,
    RideOffer,
    RideQuery,
    RoadLeg,
    RoadOffer,
    RoadQuery,
    StayOffer,
    StayQuery,
    StayResults,
    Ticket,
    TourQuery,
    TourResults,
    TripOption,
    TripQuery,
    TripResults,
)
from app.search.tours import TourSearch
from app.search.towns import Halts

MAX_FLIGHTS = 20
# The cheapest first, so a short list would lose the good ones behind the cheap flats.
MAX_STAYS = 60
MAX_DATES = 5
OUTSKIRTS_KM = 3
# "0,5 km do: Plac targowy", but not "2,2 km do: Centrum".
TO_SIGHT = re.compile(r" do: (?!centrum)", re.IGNORECASE)
TRIP_DATE_OPTIONS = 3
STAYS_PER_DATE = 3
# Two purchases instead of one have to be worth it.
SEPARATE_PRICE = Decimal("0.97")
# Google takes more, but each one makes its answer slower.
GOOGLE_AIRPORTS = 7
# Further than this a return ticket is much cheaper than two one-way ones.
LONG_FLIGHT_KM = 4000
# How far somebody may go to a cheaper airport: three or four hours by train.
OTHER_AIRPORT_KM = 350
# Over the border only these, because people from Poland do go there. The circle around Gdańsk has
# Sweden in it as well.
FOREIGN_AIRPORTS = {"BER", "PRG", "VIE", "BTS", "OSR"}
# The nearest one is enough to choose the days, and the calendar allows few questions.
CALENDAR_AIRPORTS = 1

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class NearbyFare:
    """A flight from, or home to, an airport in another town than theirs."""

    city: str  # in English
    country: str | None
    airport: str
    km: int  # from home in a straight line
    flight: FlightOffer


class SearchEngine:
    """Asks the sources, compares prices and sorts. No language model takes part in it.

    Warnings and source errors are in Polish, because the screen shows them to the user.
    """

    def __init__(
        self,
        places: PlaceResolver,
        kiwi: KiwiFlights,
        trivago: TrivagoStays,
        google: SerpApiFlights | None = None,
        skiplagged: SkiplaggedFlights | None = None,
        beaches: Beaches | None = None,
        tours: TourSearch | None = None,
        sights: Sights | None = None,
        rides: RideSearch | None = None,
        roads: RoadSearch | None = None,
        hire: CarRentalBrain | None = None,
        campsites: Campsites | None = None,
    ) -> None:
        self._places = places
        self._kiwi = kiwi
        self._trivago = trivago
        self._google = google
        self._skiplagged = skiplagged
        self._beaches = beaches
        self._tours = tours
        self._sights = sights
        self._rides = rides or RideSearch(places, kiwi)
        self._roads, self._hire, self._campsites = roads, hire, campsites

    async def sight(self, name: str, town: str) -> Sight:
        """When a museum or another sight is open. Empty when nobody knows."""
        return await self._sights.find(name, town) if self._sights else Sight()

    async def check_place(self, text: str) -> str:
        """How the sources will read this name. Raises PlaceError when it is not one city."""
        place = await self._places.resolve(text)
        return ", ".join(filter(None, [place.name, place.country]))

    async def polish_name(self, city: str, country: str | None) -> str:
        """The name of a city from `explore` that can be searched and shown to the user."""
        return await self._places.polish_name(city, country)

    async def where(self, text: str) -> Point | None:
        """The middle of a city, to measure how far apart the stops of a route are."""
        place = await self._places.resolve(text)
        return None if place.latitude is None else (place.latitude, place.longitude)

    async def rides(
        self, query: RideQuery, quick: bool = False
    ) -> tuple[list[RideOffer], list[str]]:
        """Ways to get from one stop of a route to the next one, by every means of transport, and
        warnings about the sources that did not answer."""
        return await self._rides.search(query, quick)

    async def road(self, query: RoadQuery) -> RoadOffer:
        """The whole way by car, with the fuel and the tolls."""
        if self._roads is None:
            raise ProviderError("Koszt drogi autem jest wyłączony")
        return await self._roads.search(query)

    async def halts(self, road: RoadOffer, leg: RoadLeg, nights: int, count: int) -> list[Halts]:
        """Towns to sleep in on a long drive of this way, in several versions."""
        if self._roads is None:
            raise ProviderError("Koszt drogi autem jest wyłączony")
        return await self._roads.halts(road, leg, nights, count)

    async def hire(self, query: HireQuery) -> HireOffer | None:
        """The cheapest hired car that suits them, or None when there is none."""
        if self._hire is None:
            raise ProviderError("Ceny wynajmu aut są wyłączone")
        return await self._hire.search(query)

    async def explore(self, query: FlightQuery, country: str | None) -> list[CityFlight]:
        """The cheapest flight to each city in an area, such as a country or an island.

        The area is the destination of the query, in English. SerpApi is not asked.
        """
        origins = await asyncio.gather(*(self._places.resolve(o) for o in query.origins))
        answers = await asyncio.gather(
            *(self._kiwi.explore(query, origin, query.destination) for origin in origins),
            return_exceptions=True,
        )
        failures = [a for a in answers if isinstance(a, BaseException)]
        for failure in failures:
            if len(failures) == len(answers) or not isinstance(failure, ProviderError):
                raise failure
        area = country_key(country or query.destination)
        cities: dict[tuple[str, str | None], CityFlight] = {}
        for found in (f for a in answers if not isinstance(a, BaseException) for f in a):
            there = country_key(found.country)
            # Kiwi guesses when it does not know a name: Sopot becomes Zürich.
            if country and there != area:
                continue
            # The cheapest flights from Warsaw to all of Europe include Gdańsk.
            if not country and there == country_key(found.from_country) != area:
                continue
            best = cities.setdefault((found.city, found.country), found)
            if found.flight.total_price < best.flight.total_price:
                cities[found.city, found.country] = found
        return sorted(cities.values(), key=lambda c: c.flight.total_price)

    async def fares(self, query: FlightQuery) -> list[FlightOffer]:
        """The cheapest easy flights in a long time, such as half a year, from one question."""
        origin, destination = await asyncio.gather(
            self._places.resolve(query.origins[0]), self._places.resolve(query.destination)
        )
        return [found.flight for found in await self._kiwi.fares(query, origin, destination)]

    async def fares_nearby(
        self, query: FlightQuery, homes: list[str], back: bool = False
    ) -> list[NearbyFare]:
        """The cheapest easy flights from airports a few hours away from the first of `homes`,
        without those that the others already have. With `back` the query is about the way home."""
        end, *towns = await asyncio.gather(
            self._places.resolve(query.origins[0] if back else query.destination),
            *(self._places.resolve(name) for name in homes),
        )
        home = located(towns[0])
        if home.latitude is None:
            return []
        circle = around(home, OTHER_AIRPORT_KM)
        found = await self._kiwi.fares(query, *((end, circle) if back else (circle, end)))
        theirs = {code for town in towns for code in airports_of(town)}
        # A note may hold only the code of an airport. Everybody here starts from Poland then.
        country = country_key(home.country or "Poland")
        fares = []
        for one in found:
            leg = one.flight.outbound
            code = leg[-1].to_airport if back else leg[0].from_airport
            where = (one.city, one.country) if back else (one.from_city, one.from_country)
            km = km_to(code, home)
            if km is None or code in theirs:
                continue
            if country_key(where[1]) == country or code in FOREIGN_AIRPORTS:
                fares.append(NearbyFare(*where, code, round(km), one.flight))
        return fares

    async def flights(
        self, query: FlightQuery, compare: bool = True, google: bool = True
    ) -> FlightResults:
        """With compare=False only Kiwi is asked, once, which is quicker and saves the limits.
        With google=False every source but Google."""
        offers, warnings = await self._compare_flights(query, compare, google)
        shown = offers[:MAX_FLIGHTS]
        # Pairs of one-way tickets are many and all on the same dates. Without this they could
        # push every other date out of the list.
        shown += [o for o in cheapest_per_dates(offers)[:MAX_DATES] if o not in shown]
        return FlightResults(offers=shown, warnings=warnings)

    async def _compare_flights(
        self, query: FlightQuery, compare: bool = True, google: bool = True
    ) -> tuple[list[FlightOffer], list[str]]:
        destination, *origins = await asyncio.gather(
            self._places.resolve(query.destination),
            *(self._places.resolve(o) for o in query.origins),
        )
        if not compare:
            offers, warnings = await self._ask_kiwi(query, origins, destination)
            return merge_flights(offers), warnings
        kiwi, pairs, direct = await asyncio.gather(
            self._ask_kiwi(query, origins, destination),
            self._kiwi_pairs(query, origins, destination),
            self._ask_skiplagged(query, origins, destination),
            return_exceptions=True,
        )
        for answer in (kiwi, pairs, direct):
            if isinstance(answer, BaseException) and not isinstance(answer, ProviderError):
                raise answer
        # These two only add to Kiwi, so their failure is worth a line in the log, not a warning.
        extra: list[FlightOffer] = []
        for answer in (pairs, direct):
            if isinstance(answer, ProviderError):
                log.warning("A flight source failed: %s", answer)
            else:
                extra += answer
        if isinstance(kiwi, ProviderError):
            if google:
                return await self._without_kiwi(query, origins, destination, extra, kiwi)
            if not extra:
                raise kiwi
            offers, warnings = [], [f"{kiwi}. Pokazuję loty z innych źródeł"]
        else:
            offers, warnings = kiwi
        offers = merge_flights([*offers, *worth_two_tickets(extra, offers)])
        if offers and google:
            more, problem = await self._second_opinion(query, offers)
            offers = merge_flights([*offers, *more])
            warnings += problem
        return offers, warnings

    async def _without_kiwi(
        self,
        query: FlightQuery,
        origins: list[Place],
        destination: Place,
        direct: list[FlightOffer],
        silence: ProviderError,
    ) -> tuple[list[FlightOffer], list[str]]:
        """Google and Skiplagged alone. They answer about one pair of dates, so when the dates may
        move, a calendar of fares chooses them."""
        if query.flex_days and (day := await self._best_day(query, origins, destination)):
            stay = timedelta(days=query.nights or 0)
            query = query.model_copy(
                update={
                    "departure_date": day,
                    "return_date": day + stay if query.return_date else None,
                    "flex_days": 0,
                    "nights_tolerance": 0,
                }
            )
            try:
                direct = await self._ask_skiplagged(query, origins, destination)
            except ProviderError as error:
                log.warning("A flight source failed: %s", error)
                direct = []
        start = [code for origin in origins for code in airports_of(origin)][:GOOGLE_AIRPORTS]
        end = airports_of(destination)[:GOOGLE_AIRPORTS]
        found: list[FlightOffer] = []
        problems = ["Google Flights jest wyłączone"]
        if self._google and start and end and not query.checked_bags:
            try:
                found = await self._google.search(
                    query,
                    set(start),
                    set(end),
                    query.departure_date,
                    query.return_date,
                    separate=not _is_far(origins[0], destination),
                )
                problems = []
            except ProviderError as error:
                problems = [str(error)]
        elif query.checked_bags:
            problems = ["Google Flights nie liczy dużych bagaży"]
        if not (offers := merge_flights([*direct, *found])) and problems:
            raise ProviderError("; ".join([str(silence), *problems]))
        return offers, [f"{silence}. Pokazuję loty z innych źródeł", *problems]

    async def _best_day(
        self, query: FlightQuery, origins: list[Place], destination: Place
    ) -> date | None:
        """The day to leave with the lowest sum of both fares, or None when nobody knows."""
        stay = timedelta(days=query.nights or 0)
        reach = timedelta(days=query.flex_days)
        first = max(query.departure_date - reach, query.earliest or date.min, date.today())
        last = min(query.departure_date + reach, query.latest - stay if query.latest else date.max)
        there, back = await asyncio.gather(
            self._calendar(query, origins, [destination], first, last),
            self._calendar(query, [destination], origins, first + stay, last + stay)
            if query.return_date
            else _nothing(),
        )
        sums = {
            day: price + back.get(day + stay, 0)
            for day, price in there.items()
            if (not query.return_date or day + stay in back)
            and query.allows(day, day + stay if query.return_date else None)
        }
        return min(sums, key=sums.__getitem__, default=None)

    async def cheapest_days(
        self, query: FlightQuery, homes: list[str], home: bool, first: date, last: date
    ) -> dict[date, float]:
        """Rough fares by the day, one way, to choose the days before any exact question. The way
        home when `home`, and then `query` starts in the last town. Empty when nobody knows."""
        towns = await asyncio.gather(*(self._places.resolve(name) for name in homes))
        other = await self._places.resolve(query.origins[0] if home else query.destination)
        ways = ([other], towns) if home else (towns, [other])
        return await self._calendar(query, *ways, first, last)

    async def _calendar(
        self, query: FlightQuery, origins: list[Place], ends: list[Place], first: date, last: date
    ) -> dict[date, float]:
        if self._skiplagged is None or first > last:
            return {}
        start, end = (
            [code for place in places for code in airports_of(place)[:CALENDAR_AIRPORTS]]
            for places in (origins, ends)
        )
        try:
            return await self._skiplagged.cheapest_days(query, start, end, first, last)
        except ProviderError as error:
            log.warning("The calendar of fares failed: %s", error)
            return {}

    async def google_ways(
        self, there: FlightQuery, back: FlightQuery, homes: list[str]
    ) -> tuple[dict[str, tuple[list[FlightOffer], list[FlightOffer]]], list[str]]:
        """Google's one-way flights to the first town of a route and home from the last one, by
        the home. One question each way for all homes, because the free ones are few."""
        if self._google is None:
            return {}, ["Ceny lotów są bez porównania z Google Flights"]
        if there.checked_bags:
            return {}, ["Google Flights nie liczy dużych bagaży, więc nie ma stamtąd cen"]
        first, last, *towns = await asyncio.gather(
            *(self._places.resolve(name) for name in (there.destination, back.origins[0], *homes))
        )
        codes = {home: airports_of(town) for home, town in zip(homes, towns, strict=True)}
        ours = set([code for group in codes.values() for code in group][:GOOGLE_AIRPORTS])
        try:
            out, returns = await asyncio.gather(
                self._google.search(
                    there,
                    ours,
                    set(airports_of(first)[:GOOGLE_AIRPORTS]),
                    there.departure_date,
                    None,
                ),
                self._google.search(
                    back, set(airports_of(last)[:GOOGLE_AIRPORTS]), ours, back.departure_date, None
                ),
            )
        except ProviderError as error:
            return {}, [str(error)]
        return {
            home: (
                [o for o in out if o.outbound[0].from_airport in near],
                [o for o in returns if o.outbound[-1].to_airport in near],
            )
            for home, near in codes.items()
        }, []

    async def _ask_kiwi(
        self, query: FlightQuery, origins: list[Place], destination: Place
    ) -> tuple[list[FlightOffer], list[str]]:
        # Flexible dates return only the 15 cheapest flights, so the dates the user gave are
        # asked about separately and can never lose to a missing answer. With `earliest` they named
        # only a month, and then the day in the query is just its middle.
        variants = [query]
        if (query.flex_days and not query.earliest) or query.nights_tolerance:
            variants.append(query.model_copy(update={"flex_days": 0, "nights_tolerance": 0}))
        answers = await asyncio.gather(
            *(
                self._kiwi.search(variant, origin, destination)
                for origin in origins
                for variant in variants
            ),
            return_exceptions=True,
        )
        offers: list[FlightOffer] = []
        warnings: list[str] = []
        failures = 0
        for answer in answers:
            if isinstance(answer, ProviderError):
                failures += 1
                warnings.append(str(answer))
            elif isinstance(answer, BaseException):
                raise answer
            else:
                offers += answer[0]
                warnings += [w for w in answer[1] if w not in warnings]
        if failures == len(answers):
            raise ProviderError("; ".join(dict.fromkeys(warnings)))
        return offers, warnings

    async def _kiwi_pairs(
        self, query: FlightQuery, origins: list[Place], destination: Place
    ) -> list[FlightOffer]:
        found = await asyncio.gather(
            *(self._kiwi.search_separately(query, origin, destination) for origin in origins)
        )
        return [offer for offers in found for offer in offers]

    async def _ask_skiplagged(
        self, query: FlightQuery, origins: list[Place], destination: Place
    ) -> list[FlightOffer]:
        # Its prices never include bags, so they would look cheaper than they are.
        if self._skiplagged is None or query.cabin_bags or query.checked_bags:
            return []
        start = list(dict.fromkeys(code for origin in origins for code in airports_of(origin)))
        end = airports_of(destination)
        return await self._skiplagged.search(query, start, end) if start and end else []

    async def _second_opinion(
        self, query: FlightQuery, offers: list[FlightOffer]
    ) -> tuple[list[FlightOffer], list[str]]:
        """Google Flights through SerpApi, on the best dates."""
        best = min(offers, key=lambda o: (o.tiring, o.total_price))
        if self._google is None:
            return [], ["Ceny lotów są bez porównania z Google Flights"]
        if query.checked_bags:
            return [], ["Google Flights nie liczy dużych bagaży, więc nie ma stamtąd cen"]
        try:
            found = await self._google.search(
                query,
                origins={o.outbound[0].from_airport for o in offers},
                destinations={o.outbound[-1].to_airport for o in offers},
                departure=best.outbound[0].departure.date(),
                back=best.dates[1],
                separate=only_low_cost(best),
            )
        except ProviderError as error:
            return [], [str(error)]
        return found, []

    async def stays(self, query: StayQuery, around: Point | None = None) -> StayResults:
        """`around` moves the search from the middle of the city to another point."""
        place = await self._places.resolve(query.destination)
        if query.camping:
            return await self._campsites_near(query, place)
        middle = replace(place, latitude=around[0], longitude=around[1]) if around else place
        offers, confirmed = await self._trivago.search(query, middle)
        offers.sort(key=lambda o: o.total_price)
        _locate(offers, query, place)
        return StayResults(
            offers=offers[:MAX_STAYS],
            price_floor_confirmed=confirmed,
            airbnb_url=airbnb_url(query, place),
        )

    async def _campsites_near(self, query: StayQuery, place: Place) -> StayResults:
        if self._campsites is None:
            raise ProviderError("Wyszukiwanie kempingów jest wyłączone")
        offers = await self._campsites.search(query, place)
        _locate(offers, query, place)
        return StayResults(offers=offers, price_floor_confirmed=True)

    async def beaches(self, destination: str) -> list[Point]:
        """Points along the beaches around a city, those next to the centre first.

        Raises ProviderError when nobody knows.
        """
        place = await self._places.resolve(destination)
        if self._beaches is None or place.latitude is None:
            raise ProviderError("Nie wiem, gdzie są tam plaże")
        centre = (place.latitude, place.longitude)
        return sorted(await self._beaches.around(place), key=lambda p: distance(centre, p))

    async def points_around(self, destination: str) -> list[Point]:
        """Four points a few kilometres from the centre, one in each direction."""
        place = await self._places.resolve(destination)
        if place.latitude is None or place.longitude is None:
            return []
        north = OUTSKIRTS_KM / 111  # A degree of latitude is 111 km everywhere.
        east = north / max(cos(radians(place.latitude)), 0.1)
        steps = [(north, 0), (-north, 0), (0, east), (0, -east)]
        return [(place.latitude + a, place.longitude + b) for a, b in steps]

    async def tours(self, query: TourQuery) -> TourResults:
        """Guided tours at the destination, the ones that fit best first."""
        if self._tours is None:
            raise ProviderError("Wyszukiwanie wycieczek jest wyłączone")
        return await self._tours.search(query)

    async def trips(self, query: TripQuery) -> TripResults:
        """Cheapest flight + stay together.

        The cheapest flight alone can force a longer or pricier stay, so for a few of the
        cheapest pairs of dates we price the stay too and compare the sums.
        """
        flights, warnings = await self._compare_flights(query.flight)
        by_dates = cheapest_per_dates(flights)[:TRIP_DATE_OPTIONS]
        stay_queries = [self._stay_query(query, flight) for flight in by_dates]
        answers = await asyncio.gather(
            *(self.stays(q) for q in stay_queries), return_exceptions=True
        )
        options: list[TripOption] = []
        failed: list[str] = []
        for flight, answer in zip(by_dates, answers, strict=True):
            if isinstance(answer, ProviderError):
                failed.append(str(answer))
            elif isinstance(answer, BaseException):
                raise answer
            else:
                options += [combine(flight, stay) for stay in answer.offers[:STAYS_PER_DATE]]
        if by_dates and len(failed) == len(by_dates):
            raise ProviderError("; ".join(sorted(set(failed))))
        options.sort(key=lambda o: o.total_price)
        base = query.flight
        place = await self._places.resolve(base.destination)
        shown = stay_queries[0] if stay_queries else self._stay_query(query, None)
        return TripResults(
            options=options, airbnb_url=airbnb_url(shown, place), warnings=warnings + failed
        )

    @staticmethod
    def _stay_query(query: TripQuery, flight: FlightOffer | None) -> StayQuery:
        base = query.flight
        check_in, check_out = flight.dates if flight else (base.departure_date, base.return_date)
        return StayQuery(
            destination=base.destination,
            check_in=check_in,
            check_out=check_out,
            adults=base.adults,
            children_ages=query.children_ages,
            rooms=query.rooms,
            min_rating=query.min_rating,
            currency=base.currency,
        )


def measure_beach(offers: list[StayOffer], beaches: list[Point]) -> None:
    for offer in offers:
        if here := _where(offer):
            offer.beach_m = nearest(here, beaches)


def _locate(offers: list[StayOffer], query: StayQuery, place: Place) -> None:
    for offer in offers:
        offer.city = query.destination
        if (here := _where(offer)) and place.latitude is not None:
            offer.centre_m = nearest(here, [(place.latitude, place.longitude)])
            offer.location_hint = _location(offer, place)


def _location(stay: StayOffer, place: Place) -> str:
    """Such as "Lizbona, 1,3 km od centrum", with the distance the agent reads as well.

    Trivago has its own middle of a city, sometimes 15 km from ours. The card said one thing and
    the agent another. Its distances to sights stay, because they say something more.
    """
    town, _, _ = (stay.location_hint or "").rpartition(", ")
    metres = stay.centre_m or 0
    far = f"{metres / 1000:.1f} km".replace(".", ",") if metres >= 100 else "poniżej 100 m"
    ours = f"{far} od: {place.centre}" if place.centre else f"{far} od centrum"
    sight = stay.location_hint if TO_SIGHT.search(stay.location_hint or "") else town
    return ", ".join(filter(None, [sight, ours]))


def _where(stay: StayOffer) -> Point | None:
    if stay.latitude is None or stay.longitude is None:
        return None
    return stay.latitude, stay.longitude


def merge_flights(offers: list[FlightOffer]) -> list[FlightOffer]:
    """Joins identical flights sold by several sites and keeps the cheapest link on top."""
    best: dict[tuple[str, ...], FlightOffer] = {}
    for offer in sorted(offers, key=lambda o: o.total_price):
        kept = best.setdefault(offer.flight_key, offer)
        if kept is not offer:
            _add_price(kept, offer)
            for mine, theirs in zip(kept.tickets, offer.tickets, strict=False):
                _add_price(mine, theirs)
    return list(best.values())


def _add_price[T: (FlightOffer, Ticket)](kept: T, offer: T) -> None:
    if offer.provider not in {kept.provider, *(p.provider for p in kept.other_prices)}:
        price = offer.model_dump(include={"provider", "seller", "total_price", "url"})
        kept.other_prices.append(PriceSource(**price))


def _is_far(start: Place, end: Place) -> bool:
    points = [(place.latitude, place.longitude) for place in (start, end)]
    return not any(None in point for point in points) and distance_km(*points) > LONG_FLIGHT_KM


async def _nothing() -> dict[date, float]:
    return {}


def worth_two_tickets(pairs: list[FlightOffer], returns: list[FlightOffer]) -> list[FlightOffer]:
    """Drops pairs that save next to nothing on the very same flights in one ticket."""
    prices = {o.flight_key: o.total_price for o in returns}
    return [
        pair
        for pair in pairs
        if not pair.tickets
        or pair.flight_key not in prices
        or pair.total_price < prices[pair.flight_key] * SEPARATE_PRICE
    ]


def is_direct(flight: FlightOffer) -> bool:
    return len(flight.outbound) == 1 and len(flight.inbound) <= 1


def cheapest_per_dates(offers: list[FlightOffer]) -> list[FlightOffer]:
    best: dict[object, FlightOffer] = {}
    for offer in sorted(offers, key=lambda o: o.total_price):
        arrival, back = offer.dates
        if back and back > arrival:
            best.setdefault((arrival, back), offer)
    return list(best.values())


def combine(flight: FlightOffer, stay: StayOffer) -> TripOption:
    return TripOption(
        flight=flight,
        stay=stay,
        total_price=flight.total_price + stay.total_price,
        currency=flight.currency,
    )


def airbnb_url(query: StayQuery, place: Place) -> str:
    """Airbnb forbids automated access, so we only build a link for the user to open."""
    where = ", ".join(filter(None, [place.name, place.country]))
    params = {
        "checkin": query.check_in.isoformat(),
        "checkout": query.check_out.isoformat(),
        "adults": query.adults,
        "children": len(query.children_ages),
    }
    return f"https://www.airbnb.pl/s/{quote(where, safe='')}/homes?{urlencode(params)}"
