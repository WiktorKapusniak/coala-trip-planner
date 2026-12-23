from datetime import date
from decimal import Decimal

import httpx
import pytest

from app.search.engine import SearchEngine, airbnb_url
from app.search.providers.base import ProviderError
from app.search.providers.kiwi import KiwiFlights
from app.search.providers.serpapi import SerpApiFlights
from app.search.providers.trivago import TrivagoStays
from app.search.schemas import FlightQuery, StayQuery, TripQuery
from tests.conftest import BARCELONA, FakePlaces, FakeTool, load
from tests.test_trivago import NOTHING, hotel

FLIGHT = FlightQuery.model_construct(
    origins=["Warszawa"],
    destination="Barcelona",
    departure_date=date(2027, 5, 8),
    return_date=date(2027, 5, 15),
)


def segment(number: str, start: str, end: str, day: str) -> dict:
    names = {"WMI": ("Warsaw", "Poland"), "BCN": ("Barcelona", "Spain")}
    return {
        "from": start,
        "to": end,
        "fromCity": names[start][0],
        "fromCountry": names[start][1],
        "toCity": names[end][0],
        "toCountry": names[end][1],
        "carrierName": "Ryanair",
        "flightNumber": number,
        "departureTime": f"{day}T09:20:00",
        "arrivalTime": f"{day}T12:20:00",
    }


def itinerary(price: int, there: str = "2027-05-08", back: str = "2027-05-15") -> dict:
    return {
        "price": price,
        "bookingUrl": "https://kiwi.com/u/x",
        "outbound": {"segments": [segment("FR4083", "WMI", "BCN", there)]},
        "inbound": {"segments": [segment("FR4084", "BCN", "WMI", back)]},
    }


def engine(kiwi: FakeTool, trivago: FakeTool | None = None, google=None) -> SearchEngine:
    return SearchEngine(
        FakePlaces(), KiwiFlights(kiwi), TrivagoStays(trivago or FakeTool()), google
    )


def google(handler) -> SerpApiFlights:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return SerpApiFlights(client, "secret-key")


async def test_same_flight_from_two_sources_becomes_one_offer():
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.params)
        back = "departure_token" in request.url.params
        return httpx.Response(
            200, json=load("serpapi_way_back.json" if back else "serpapi_way_there.json")
        )

    # LOT is the cheapest and is no low-cost airline, so Google is asked about return tickets.
    lot = itinerary(650)
    lot["outbound"]["segments"][0]["flightNumber"] = "LO435"
    kiwi = FakeTool({"itineraries": [itinerary(734), lot]})
    results = await engine(kiwi, google=google(answer)).flights(FLIGHT)
    assert [p["type"] for p in asked] == ["1", "1"]
    assert len(results.offers) == 2
    offer = results.offers[0]
    assert (offer.provider, offer.total_price) == ("google_flights", Decimal(640))
    assert [(p.provider, p.total_price) for p in offer.other_prices] == [("kiwi", Decimal(734))]
    assert results.warnings == []


async def test_low_cost_ways_are_bought_separately_and_remembered():
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.params)
        back = request.url.params["departure_id"] == "BCN"
        return httpx.Response(
            200, json=load("serpapi_way_back.json" if back else "serpapi_way_there.json")
        )

    kiwi = FakeTool(*[{"itineraries": [itinerary(1300)]}] * 2)
    search = engine(kiwi, google=google(answer))
    first = await search.flights(FLIGHT)
    # Two ways there and one way back give two pairs.
    assert [o.total_price for o in first.offers] == [1280, 1820]
    assert [(t.route, t.total_price) for t in first.offers[0].tickets] == [
        ("WMI–BCN", 640),
        ("BCN–WMI", 640),
    ]
    again = await search.flights(FLIGHT)
    assert [p["type"] for p in asked] == ["2", "2"]
    assert again.offers[0].checked_at == first.offers[0].checked_at


async def test_second_source_failure_is_a_warning_and_hides_the_key():
    results = await engine(
        FakeTool({"itineraries": [itinerary(734)]}), google=google(lambda _: httpx.Response(429))
    ).flights(FLIGHT)
    assert results.offers[0].total_price == 734
    assert "limit SerpApi" in results.warnings[0]
    assert "secret-key" not in results.warnings[0]


async def test_no_flight_source_is_an_error():
    with pytest.raises(ProviderError):
        await engine(FakeTool(ProviderError("Kiwi is down"))).flights(FLIGHT)


async def test_trip_compares_sums_not_flights():
    """The cheaper flight comes with a pricier hotel, so the other dates win."""
    kiwi = FakeTool({"itineraries": [itinerary(400, "2027-05-05", "2027-05-12"), itinerary(500)]})

    class Trivago:
        async def __call__(self, tool, arguments):
            if "price_range" in arguments:
                return NOTHING
            price = 3000 if arguments["arrival"] == "2027-05-05" else 2000
            return {"accommodations": [hotel("h", price)]}

    query = TripQuery.model_construct(flight=FLIGHT, children_ages=[], rooms=1, min_rating=None)
    results = await SearchEngine(FakePlaces(), KiwiFlights(kiwi), TrivagoStays(Trivago())).trips(
        query
    )
    assert [o.total_price for o in results.options] == [2500, 3400]
    assert results.options[0].flight.total_price == 500
    assert results.options[0].stay.check_in == date(2027, 5, 8)


def test_airbnb_link_carries_the_whole_question():
    query = StayQuery(
        destination="Barcelona",
        check_in=date(2027, 5, 8),
        check_out=date(2027, 5, 15),
        children_ages=[4],
    )
    assert airbnb_url(query, BARCELONA) == (
        "https://www.airbnb.pl/s/Barcelona%2C%20Spain/homes"
        "?checkin=2027-05-08&checkout=2027-05-15&adults=2&children=1"
    )


async def test_flexible_search_also_asks_about_the_exact_dates():
    kiwi = FakeTool(
        {"itineraries": [itinerary(900, "2027-05-05", "2027-05-12")]},
        {"itineraries": [itinerary(800)]},
    )
    results = await engine(kiwi).flights(FLIGHT.model_copy(update={"flex_days": 3}))
    assert [o.total_price for o in results.offers] == [800, 900]
