import asyncio
from urllib.parse import quote, urlencode

from app.search.places import Place, PlaceResolver, country_key
from app.search.providers.base import ProviderError
from app.search.providers.kiwi import KiwiFlights
from app.search.providers.serpapi import SerpApiFlights, only_low_cost
from app.search.providers.trivago import TrivagoStays
from app.search.schemas import (
    CityFlight,
    FlightOffer,
    FlightQuery,
    FlightResults,
    PriceSource,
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
MAX_STAYS = 30
TRIP_DATE_OPTIONS = 3
STAYS_PER_DATE = 3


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
        tours: TourSearch | None = None,
    ) -> None:
        self._places = places
        self._kiwi = kiwi
        self._trivago = trivago
        self._google = google
        self._tours = tours

    async def check_place(self, text: str) -> str:
        """How the sources will read this name. Raises PlaceError when it is not one city."""
        place = await self._places.resolve(text)
        return ", ".join(filter(None, [place.name, place.country]))

    async def polish_name(self, city: str, country: str | None) -> str:
        """The name of a city from `explore` that can be searched and shown to the user."""
        return await self._places.polish_name(city, country)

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
        """With compare=False only Kiwi is asked, which saves the monthly limit of SerpApi."""
        offers, warnings = await self._compare_flights(query, compare)
        return FlightResults(offers=offers[:MAX_FLIGHTS], warnings=warnings)

    async def _compare_flights(
        self, query: FlightQuery, compare: bool = True
    ) -> tuple[list[FlightOffer], list[str]]:
        destination, *origins = await asyncio.gather(
            self._places.resolve(query.destination),
            *(self._places.resolve(o) for o in query.origins),
        )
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
            raise ProviderError("; ".join(warnings))
        if offers and compare:
            more, problem = await self._second_opinion(query, offers)
            offers += more
            warnings += problem
        return merge_flights(offers), warnings

    async def _second_opinion(
        self, query: FlightQuery, offers: list[FlightOffer]
    ) -> tuple[list[FlightOffer], list[str]]:
        if self._google is None:
            return [], ["Ceny lotów pochodzą tylko z Kiwi, bez porównania z Google Flights"]
        if query.checked_bags:
            return [], ["Ceny lotów pochodzą tylko z Kiwi: Google Flights nie liczy dużych bagaży"]
        best = min(offers, key=lambda o: (o.tiring, o.total_price))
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

    async def stays(self, query: StayQuery) -> StayResults:
        place = await self._places.resolve(query.destination)
        offers, confirmed = await self._trivago.search(query, place)
        offers.sort(key=lambda o: o.total_price)
        return StayResults(
            offers=offers[:MAX_STAYS],
            price_floor_confirmed=confirmed,
            airbnb_url=airbnb_url(query, place),
        )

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
