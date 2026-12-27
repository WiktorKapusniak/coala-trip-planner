"""A world with invented prices, so a test talk is repeatable and asks no real source.

Everything above the sources is the real code: comparing, sorting, routes and savings. A price
depends only on the question, so the same question always has the same answer. Names of places are
real and come from Open-Meteo, because the model may ask for any town.
"""

import hashlib
from collections.abc import Iterator
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import quote

from app.search.airports import airports_of
from app.search.engine import SearchEngine
from app.search.places import Place, PlaceResolver, country_key
from app.search.providers.base import ProviderError
from app.search.providers.openfootball import Match
from app.search.providers.openvan import Drive, Toll, Tolls
from app.search.providers.virail import distance
from app.search.rides import RideSearch
from app.search.roads import RoadSearch
from app.search.schemas import (
    CityFlight,
    FlightOffer,
    FlightQuery,
    HireOffer,
    HireQuery,
    RideOffer,
    RideQuery,
    Segment,
    StayOffer,
    StayQuery,
    TourOffer,
    TourQuery,
    TourResults,
)

SELLER = "Przykład"
URL = "https://example.com/"
# Where `explore` looks, because nobody lists the towns of a country without a source.
CITIES = [
    ("Barcelona", "Spain", 41.39, 2.17),
    ("Málaga", "Spain", 36.72, -4.42),
    ("Valencia", "Spain", 39.47, -0.38),
    ("Palma", "Spain", 39.57, 2.65),
    ("Rome", "Italy", 41.89, 12.51),
    ("Naples", "Italy", 40.85, 14.27),
    ("Palermo", "Italy", 38.13, 13.34),
    ("Catania", "Italy", 37.49, 15.07),
    ("Bari", "Italy", 41.12, 16.87),
    ("Athens", "Greece", 37.98, 23.73),
    ("Thessaloniki", "Greece", 40.64, 22.94),
    ("Chania", "Greece", 35.51, 24.03),
    ("Rhodes", "Greece", 36.43, 28.22),
    ("Split", "Croatia", 43.51, 16.44),
    ("Dubrovnik", "Croatia", 42.65, 18.09),
    ("Lisbon", "Portugal", 38.72, -9.13),
    ("Porto", "Portugal", 41.15, -8.61),
    ("Faro", "Portugal", 37.02, -7.93),
    ("Valletta", "Malta", 35.90, 14.51),
    ("Larnaca", "Cyprus", 34.92, 33.63),
    ("Tirana", "Albania", 41.33, 19.82),
    ("Nice", "France", 43.70, 7.27),
    ("Paris", "France", 48.85, 2.35),
    ("Stockholm", "Sweden", 59.33, 18.07),
    ("Oslo", "Norway", 59.91, 10.75),
    ("Copenhagen", "Denmark", 55.68, 12.57),
    ("Edinburgh", "United Kingdom", 55.95, -3.20),
    ("Budapest", "Hungary", 47.50, 19.04),
    ("Marrakesh", "Morocco", 31.63, -8.01),
    ("Antalya", "Turkey", 36.91, 30.70),
]


def luck(*question: object) -> float:
    """From 0 to 1, always the same for the same question. Python's own hash changes every run."""
    text = "|".join(map(str, question))
    return int.from_bytes(hashlib.sha256(text.encode()).digest()[:4]) / 2**32


class Flights:
    """In place of KiwiFlights: three flights a day, one cheap and early with a stop."""

    # Hour of leaving, stops, and how many times the usual price.
    CHOICES = ((5, 1, 0.8), (10, 0, 1.0), (15, 0, 1.25))

    async def search(
        self, query: FlightQuery, origin: Place, destination: Place
    ) -> tuple[list[FlightOffer], list[str]]:
        days = range(-query.flex_days, query.flex_days + 1)
        offers = [o for shift in days for o in self._on(query, origin, destination, shift)]
        return sorted(offers, key=lambda o: o.total_price)[:15], []

    async def search_separately(self, *question: Any) -> list[FlightOffer]:
        return []

    async def explore(self, query: FlightQuery, origin: Place, area: str) -> list[CityFlight]:
        wanted = country_key(area)
        cities = [Place(*city) for city in CITIES]
        near = [c for c in cities if wanted in ("europe", country_key(c.country), c.name.lower())]
        return [found for city in near for found in await self.fares(query, origin, city)]

    async def fares(self, query: FlightQuery, origin: Place, destination: Place) -> list[Any]:
        found, _ = await self.search(query, origin, destination)
        return [
            CityFlight(
                city=destination.name,
                country=destination.country,
                from_city=origin.name,
                from_country=origin.country,
                flight=offer,
            )
            for offer in found[:10]
        ]

    def _on(
        self, query: FlightQuery, origin: Place, destination: Place, shift: int
    ) -> Iterator[FlightOffer]:
        start = query.departure_date + timedelta(days=shift)
        end = query.return_date and query.return_date + timedelta(days=shift)
        km = distance(origin, destination)
        codes = airports_of(origin)[:1] + airports_of(destination)[:1]
        # No coordinates: a circle around a town, which the real source reads. Nobody flies there.
        if km is None or len(set(codes)) < 2 or start <= date.today():
            return
        if not query.allows(start, end or None):
            return
        people = query.adults + query.children
        for hour, stops, factor in self.CHOICES:
            if query.max_stops is not None and stops > query.max_stops:
                continue
            ways = [(start, *codes)] + ([(end, *codes[::-1])] if end else [])
            price = sum(
                (60 + km * 0.12) * factor * (0.7 + luck(day, a, b, hour)) for day, a, b in ways
            )
            bags = 90 * query.cabin_bags * len(ways) + 180 * query.checked_bags * len(ways)
            legs = [_leg(day, a, b, hour, stops, km) for day, a, b in ways]
            yield FlightOffer(
                provider="kiwi",
                seller=SELLER,
                total_price=Decimal(round(price * people + bags)),
                currency="PLN",
                url=URL,
                outbound=legs[0],
                inbound=legs[1] if end else [],
                cabin_bags=query.cabin_bags,
                checked_bags=query.checked_bags,
            )


def _leg(day: date, start: str, end: str, hour: int, stops: int, km: float) -> list[Segment]:
    minutes = 40 + round(km / 13)
    towns = [start, "FRA", end] if stops and "FRA" not in (start, end) else [start, end]
    leave = datetime.combine(day, time(hour))
    leg = []
    for number, (a, b) in enumerate(zip(towns, towns[1:], strict=False)):
        land = leave + timedelta(minutes=minutes // (len(towns) - 1))
        flight = f"LO{100 + hour * 10 + number}"
        leg.append(
            Segment(
                carrier="LOT",
                flight_number=flight,
                from_airport=a,
                to_airport=b,
                departure=leave,
                arrival=land,
            )
        )
        leave = land + timedelta(minutes=95)
    return leg


class Stays:
    """In place of TrivagoStays: the same eight places in every town."""

    # Name, stars, rating, reviews, price of a night for two.
    PLACES = (
        ("Hostel Plecak", 1, 7.1, 420, 130),
        ("Pokoje Stare Miasto", 2, 7.8, 260, 190),
        ("Hotel Dworzec", 2, 8.0, 900, 230),
        ("Hotel Rynek", 3, 8.4, 1300, 300),
        ("Apartament Taras", None, 8.9, 180, 340),
        ("Hotel Ogród", 4, 8.8, 2100, 430),
        ("Hotel Panorama", 4, 9.1, 1500, 560),
        ("Grand Hotel", 5, 9.3, 800, 990),
    )

    async def search(self, query: StayQuery, place: Place) -> tuple[list[StayOffer], bool]:
        people = query.adults + len(query.children_ages)
        offers = []
        for number, (name, stars, rating, reviews, night) in enumerate(self.PLACES):
            price = night * (0.8 + 0.5 * luck(place.name, name, query.check_in)) * query.nights
            offer = StayOffer(
                provider="trivago",
                seller=SELLER,
                total_price=Decimal(round(price * max(1, people / 2 * 0.8))),
                currency="PLN",
                url=URL,
                name=f"{name} {place.name}",
                stay_type="hostel" if number == 0 else "hotel" if stars else "apartment",
                check_in=query.check_in,
                check_out=query.check_out,
                stars=stars,
                rating=rating,
                reviews=reviews,
                latitude=place.latitude + 0.004 * number,
                longitude=place.longitude,
            )
            if (
                rating >= float(query.min_rating or 0)
                and (stars or 0) >= (query.min_stars or 0)
                and (not query.max_total or offer.total_price <= query.max_total)
            ):
                offers.append(offer)
        return offers, True


class Campsites:
    async def search(self, query: StayQuery, place: Place) -> list[StayOffer]:
        return [
            StayOffer(
                provider="openstreetmap",
                seller="OpenStreetMap",
                total_price=Decimal(150 * query.nights),
                price_estimated=True,
                currency="PLN",
                url=URL,
                name=f"Camping {name} {place.name}",
                stay_type="campsite",
                check_in=query.check_in,
                check_out=query.check_out,
                latitude=place.latitude + 0.05 * number,
                longitude=place.longitude,
            )
            for number, name in enumerate(("Pod Dębem", "Nad Wodą", "Słoneczny"), 1)
        ]


class Tickets:
    """In place of Virail: a train and a bus between any two towns up to 900 km apart."""

    async def search(self, query: RideQuery, start: Place, end: Place) -> list[RideOffer]:
        km = distance(start, end)
        if km is None or km > 900:
            return []
        leave = datetime.combine(query.day, time(9))
        return [
            RideOffer(
                provider="virail",
                seller=SELLER,
                total_price=Decimal(round((30 + km * price) * query.people)),
                currency="PLN",
                url=URL,
                mode=mode,
                start=query.start,
                end=query.end,
                day=query.day,
                minutes=(minutes := 20 + round(km / speed * 60)),
                km=round(km),
                departure=leave,
                arrival=leave + timedelta(minutes=minutes),
                changes=0,
                people=query.people,
            )
            for mode, speed, price in (("train", 130, 0.4), ("bus", 70, 0.2))
        ]


class Roads:
    """In place of OpenVan. Straight lines, a quarter longer."""

    async def drive(self, start: Place, end: Place, fuel: str, consumption: float) -> Drive:
        km = distance(start, end)
        if km is None or km > 3500:
            raise ProviderError("OpenVan nie zna tej drogi")
        km = round(km * 1.25)
        litres = Decimal(str(round(km * consumption / 100, 1)))
        return Drive(
            km=km,
            minutes=round(km / 85 * 60 / 5) * 5,
            litres=litres,
            fuel_price=litres * Decimal("6.5"),
            countries=["PL"],
        )

    async def tolls(self, start: Place, end: Place, vehicle: str = "car") -> Tolls:
        km = distance(start, end) or 0
        return Tolls(items=[Toll(country="IT", price=Decimal(round(km * 0.03)))])


class Rates:
    async def in_pln(self, currency: str) -> Decimal:
        return Decimal("4.25")


class Cars:
    async def search(self, query: HireQuery) -> HireOffer:
        days = max(1, -(-(query.end - query.start) // timedelta(days=1)))
        return HireOffer(
            provider="car_rental_brain",
            seller=SELLER,
            total_price=Decimal(110 * days + (400 if query.pickup != query.dropoff else 0)),
            currency="PLN",
            url=URL,
            name="Fiat Panda",
            category="mini",
            automatic=query.automatic,
            seats=5,
            pickup=query.pickup,
            dropoff=query.dropoff,
            pickup_place=query.pickup,
            dropoff_place=query.dropoff,
            start=query.start,
            end=query.end,
            days=days,
            desk_open=True,
        )


class Tours:
    async def search(self, query: TourQuery) -> TourResults:
        kinds = (("z przewodnikiem", 180, 4.7, 2300), ("w małej grupie", 480, 4.9, 640))
        offers = [
            TourOffer(
                provider="viator",
                seller=SELLER,
                total_price=price * query.people,
                currency="PLN",
                # The number of a tour in the talk follows its address.
                url=f"{URL}{quote(f'{query.destination}-{query.wish}-{number}')}",
                code=f"{query.destination}-{query.wish}-{number}",
                name=f"{query.wish.capitalize()} {name}",
                people=query.people,
                price_per_person=price,
                minutes=minutes,
                starts_in=query.destination,
                rating=rating,
                reviews=reviews,
                included=["Przewodnik"],
                free_cancellation=True,
            )
            for number, (name, minutes, rating, reviews) in enumerate(kinds)
            for price in [Decimal(120 + round(200 * luck(query.wish, name)))]
        ]
        return TourResults(offers=offers if query.min_days == 1 else [])


class Beaches:
    async def around(self, place: Place) -> list[tuple[float, float]]:
        return [(place.latitude - 0.01, place.longitude)]


class Fixtures:
    async def search(self, league: str, team: str, start: date, end: date) -> list[Match]:
        return [Match(day=start, hour="21:00", home=team, away="Osasuna")]


def build(places: PlaceResolver) -> SearchEngine:
    flights, roads = Flights(), Roads()
    return SearchEngine(
        places=places,
        kiwi=flights,
        trivago=Stays(),
        beaches=Beaches(),
        tours=Tours(),
        rides=RideSearch(places, flights, tickets=Tickets(), roads=roads),
        roads=RoadSearch(places, roads, Rates()),
        hire=Cars(),
        campsites=Campsites(),
    )
