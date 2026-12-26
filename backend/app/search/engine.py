import asyncio
import logging
import re
from dataclasses import replace
from decimal import Decimal
from math import cos, radians
from urllib.parse import quote, urlencode

from app.search.airports import airports_of
from app.search.places import Place, PlaceResolver, country_key
from app.search.providers.base import ProviderError
from app.search.providers.beaches import Beaches, Point, distance, nearest
from app.search.providers.kiwi import KiwiFlights
from app.search.providers.serpapi import SerpApiFlights, only_low_cost
from app.search.providers.sights import Sight, Sights
from app.search.providers.skiplagged import NAME as SKIPLAGGED
from app.search.providers.skiplagged import SkiplaggedFlights
from app.search.providers.trivago import TrivagoStays
from app.search.rides import RideSearch
from app.search.schemas import (
    CityFlight,
    FlightOffer,
    FlightQuery,
    FlightResults,
    PriceSource,
    RideOffer,
    RideQuery,
    StayOffer,
    StayQuery,
    StayResults,
    TourQuery,
    TourResults,
    TripOption,
    TripQuery,
    TripResults,
)
from app.search.tours import TourSearch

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

log = logging.getLogger(__name__)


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

    async def flights(self, query: FlightQuery, compare: bool = True) -> FlightResults:
        """With compare=False only Kiwi is asked, once, which is quicker and saves the limits."""
        offers, warnings = await self._compare_flights(query, compare)
        shown = offers[:MAX_FLIGHTS]
        # Pairs of one-way tickets are many and all on the same dates. Without this they could
        # push every other date out of the list.
        shown += [o for o in cheapest_per_dates(offers)[:MAX_DATES] if o not in shown]
        return FlightResults(offers=shown, warnings=warnings)

    async def _compare_flights(
        self, query: FlightQuery, compare: bool = True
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
            if not extra:
                raise kiwi
            offers, warnings = [], [f"{kiwi}. Pokazuję loty z innych źródeł"]
        else:
            offers, warnings = kiwi
        offers = merge_flights([*offers, *worth_two_tickets(extra, offers)])
        if offers:
            more, problem = await self._second_opinion(query, offers)
            offers = merge_flights([*offers, *more])
            warnings += problem
        return offers, warnings

    async def _ask_kiwi(
        self, query: FlightQuery, origins: list[Place], destination: Place
    ) -> tuple[list[FlightOffer], list[str]]:
        # Flexible dates return only the 15 cheapest flights, so the dates the user gave are
        # asked about separately and can never lose to a missing answer.
        variants = [query]
        if query.flex_days or query.nights_tolerance:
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
        """Google Flights through SerpApi, unless Skiplagged has already answered the same."""
        compared = [o for o in offers if o.provider == SKIPLAGGED]
        best = min(offers, key=lambda o: (o.tiring, o.total_price))
        same_dates = any(o.dates == best.dates for o in compared)
        if same_dates and is_direct(best) and only_low_cost(best):
            return [], []
        if self._google is None:
            only_kiwi = "Ceny lotów pochodzą tylko z Kiwi, bez porównania z Google Flights"
            return [], [] if compared else [only_kiwi]
        if query.checked_bags:
            return [], ["Ceny lotów pochodzą tylko z Kiwi: Google Flights nie liczy dużych bagaży"]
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
        middle = replace(place, latitude=around[0], longitude=around[1]) if around else place
        offers, confirmed = await self._trivago.search(query, middle)
        offers.sort(key=lambda o: o.total_price)
        for offer in offers:
            offer.city = query.destination
            if (here := _where(offer)) and place.latitude is not None:
                offer.centre_m = nearest(here, [(place.latitude, place.longitude)])
                offer.location_hint = _location(offer, place)
        return StayResults(
            offers=offers[:MAX_STAYS],
            price_floor_confirmed=confirmed,
            airbnb_url=airbnb_url(query, place),
        )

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
        if kept is not offer and all(p.provider != offer.provider for p in kept.other_prices):
            if kept.provider != offer.provider:
                kept.other_prices.append(
                    PriceSource(
                        provider=offer.provider,
                        seller=offer.seller,
                        total_price=offer.total_price,
                        url=offer.url,
                    )
                )
    return list(best.values())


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
