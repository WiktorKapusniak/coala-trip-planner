from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

import httpx
import pytest

from app.search.compare import other_prices
from app.search.engine import SearchEngine, _location, airbnb_url, merge_flights
from app.search.google_link import google_link
from app.search.providers.base import ProviderError
from app.search.providers.beaches import distance
from app.search.providers.kiwi import KiwiFlights
from app.search.providers.serpapi import SerpApiFlights
from app.search.providers.skiplagged import SkiplaggedFlights
from app.search.providers.trivago import TrivagoStays
from app.search.schemas import FlightOffer, FlightQuery, Segment, StayQuery, TripQuery
from app.search.tickets import pair_tickets
from tests.conftest import BARCELONA, FakePlaces, FakeTool, load
from tests.test_agent_parts import stay
from tests.test_skiplagged import direct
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


class OneWays:
    """Answers about one-way tickets apart from the return trips, which FakeTool gives in order."""

    def __init__(self, returns: FakeTool, there: list[dict] = (), back: list[dict] = ()) -> None:
        self.returns, self.ways = returns, {"Warsaw": list(there), "Barcelona": list(back)}

    async def __call__(self, tool: str, arguments: dict) -> dict:
        if "returnDate" in arguments:
            return await self.returns(tool, arguments)
        return {"itineraries": self.ways[arguments["flyFrom"]]}


def one_way(price: int, number: str, start: str, end: str, day: str) -> dict:
    return {
        "price": price,
        "bookingUrl": f"https://kiwi.com/u/{number}",
        "outbound": {"segments": [segment(number, start, end, day)]},
    }


def engine(
    kiwi, trivago: FakeTool | None = None, google=None, skiplagged: FakeTool | None = None
) -> SearchEngine:
    return SearchEngine(
        FakePlaces(),
        KiwiFlights(OneWays(kiwi) if isinstance(kiwi, FakeTool) else kiwi),
        TrivagoStays(trivago or FakeTool()),
        google,
        SkiplaggedFlights(skiplagged) if skiplagged else None,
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
    results = await engine(kiwi, Trivago()).trips(query)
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


THERE = {"flights": [direct("FR4083", "WMI", "BCN", "2027-05-08", 631.27)]}
BACK = {"flights": [direct("FR4084", "BCN", "WMI", "2027-05-15", 585.59)]}


async def test_google_is_asked_also_when_skiplagged_knows_the_flight():
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.params)
        back = request.url.params["departure_id"] == "BCN"
        return httpx.Response(
            200, json=load("serpapi_way_back.json" if back else "serpapi_way_there.json")
        )

    kiwi = FakeTool({"itineraries": [itinerary(1309)]})
    results = await engine(kiwi, google=google(answer), skiplagged=FakeTool(THERE, BACK)).flights(
        FLIGHT
    )
    assert len(asked) == 2
    offer = results.offers[0]
    assert (offer.provider, offer.total_price) == ("skiplagged", Decimal("1216.86"))
    assert [t.route for t in offer.tickets] == ["WMI–BCN", "BCN–WMI"]
    assert {p.provider: p.total_price for p in offer.other_prices} == {
        "google_flights": 1280,
        "kiwi": 1309,
    }
    # The price of each way, so that the card can compare what is really bought.
    assert [[p.total_price for p in t.other_prices] for t in offer.tickets] == [[640], [640]]


async def test_google_alone_is_enough():
    """Kiwi blocked us, Skiplagged is off and the dates may move."""
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.params)
        back = request.url.params["departure_id"] == "BCN"
        return httpx.Response(
            200, json=load("serpapi_way_back.json" if back else "serpapi_way_there.json")
        )

    results = await engine(FakeTool(ProviderError("Kiwi milczy")), google=google(answer)).flights(
        FLIGHT
    )
    assert {o.provider for o in results.offers} == {"google_flights"}
    assert [p["departure_id"] for p in asked] == ["WAW,WMI", "BCN"]
    assert results.warnings == ["Kiwi milczy. Pokazuję loty z innych źródeł"]


async def test_calendar_chooses_the_dates_when_kiwi_is_silent():
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.params["outbound_date"])
        return httpx.Response(200, json={})

    async def skiplagged(tool: str, arguments: dict) -> dict:
        if tool == "sk_flights_search":
            return {"flights": []}
        home = arguments["origin"] == "BCN"
        prices = {"2027-05-13": 100} if home else {"2027-05-06": 90, "2027-05-07": 50}
        points = [{"departure": day, "price": price} for day, price in prices.items()]
        return {"chart": {"points": points}}

    kiwi = FakeTool(*[ProviderError("Kiwi milczy")] * 2)
    query = FLIGHT.model_copy(update={"flex_days": 3})
    results = await engine(kiwi, google=google(answer), skiplagged=skiplagged).flights(query)
    # The seventh is cheaper, but nobody knows a flight home a week later.
    assert sorted(asked) == ["2027-05-06", "2027-05-13"]
    assert results.offers == []


async def test_silence_of_every_source_is_an_error_that_names_them():
    kiwi = FakeTool(ProviderError("Kiwi milczy"))
    with pytest.raises(ProviderError, match="Kiwi milczy; .*limit SerpApi"):
        await engine(kiwi, google=google(lambda _: httpx.Response(429))).flights(FLIGHT)


async def test_google_gets_one_question_each_way_for_all_homes():
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append((request.url.params["departure_id"], request.url.params["arrival_id"]))
        back = request.url.params["departure_id"] == "BCN"
        return httpx.Response(
            200, json=load("serpapi_way_back.json" if back else "serpapi_way_there.json")
        )

    there = FLIGHT.model_copy(update={"return_date": None})
    back = there.model_copy(
        update={
            "origins": ["Barcelona"],
            "destination": "Warszawa",
            "departure_date": date(2027, 5, 15),
        }
    )
    found, warnings = await engine(FakeTool(), google=google(answer)).google_ways(
        there, back, ["Warszawa"]
    )
    assert sorted(asked) == [("BCN", "WAW,WMI"), ("WAW,WMI", "BCN")]
    out, home = found["Warszawa"]
    assert out and home and not warnings
    assert {o.outbound[0].from_airport for o in out} <= {"WAW", "WMI"}


def test_card_compares_every_ticket_with_google():
    def way(provider: str, price: int, number: str, start: str, end: str, day: int) -> FlightOffer:
        return FlightOffer(
            provider=provider,
            seller={"kiwi": "Kiwi.com", "google_flights": "Google Flights"}[provider],
            total_price=price,
            currency="PLN",
            url=f"https://{provider}.example/{start}",
            outbound=[
                Segment(
                    carrier="Ryanair",
                    flight_number=number,
                    from_airport=start,
                    to_airport=end,
                    departure=datetime(2027, 5, day, 10),
                    arrival=datetime(2027, 5, day, 13),
                )
            ],
        )

    [there] = merge_flights(
        [
            way("kiwi", 600, "FR1", "WMI", "BCN", 8),
            way("google_flights", 640, "FR1", "WMI", "BCN", 8),
        ]
    )
    pair = pair_tickets(there, way("google_flights", 500, "FR2", "BCN", "WMI", 15))
    assert pair.seller == "Kiwi.com i Google Flights"
    assert [t.seller for t in pair.tickets] == ["Kiwi.com", "Google Flights"]
    # Google sells both flights, so its sum is known.
    assert [(p.provider, p.total_price) for p in pair.other_prices] == [("google_flights", 1140)]
    [first] = other_prices(pair, 2, 0)
    assert (first.seller, first.route, first.total_price) == ("Google Flights", "WMI–BCN", 640)

    # Nobody asked Google about these flights, so there is a link without a price.
    kiwi = pair_tickets(
        way("kiwi", 6, "FR1", "WMI", "BCN", 8), way("kiwi", 5, "FR2", "BCN", "WMI", 9)
    )
    assert [(p.route, p.total_price) for p in other_prices(kiwi, 2, 0)] == [
        ("WMI–BCN", None),
        ("BCN–WMI", None),
    ]
    assert all(p.url.startswith("https://www.google.com/") for p in other_prices(kiwi, 2, 0))


async def test_skiplagged_failure_brings_google_back():
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return httpx.Response(200, json={"search_metadata": {}})

    results = await engine(
        FakeTool({"itineraries": [itinerary(1309)]}),
        google=google(answer),
        skiplagged=FakeTool(ProviderError("too many questions"), BACK),
    ).flights(FLIGHT)
    assert results.offers[0].total_price == 1309
    assert len(asked) == 2
    assert results.warnings == []


async def test_flights_survive_a_failure_of_kiwi():
    kiwi = FakeTool(ProviderError("Kiwi is down"))
    results = await engine(kiwi, skiplagged=FakeTool(THERE, BACK)).flights(FLIGHT)
    assert [o.provider for o in results.offers] == ["skiplagged"]
    assert "Kiwi is down" in results.warnings[0]


async def test_bags_are_never_priced_without_them():
    skiplagged = FakeTool()
    query = FLIGHT.model_copy(update={"cabin_bags": 1})
    results = await engine(
        FakeTool({"itineraries": [itinerary(1309)]}), skiplagged=skiplagged
    ).flights(query)
    assert skiplagged.calls == []
    assert "bez porównania z Google" in results.warnings[0]


async def test_two_one_way_tickets_from_kiwi():
    there = [
        one_way(680, "FR4083", "WMI", "BCN", "2027-05-08"),
        one_way(300, "W61379", "WMI", "BCN", "2027-05-08"),
    ]
    back = [one_way(625, "FR4084", "BCN", "WMI", "2027-05-15")]
    kiwi = OneWays(FakeTool({"itineraries": [itinerary(1309)]}), there, back)
    results = await engine(kiwi).flights(FLIGHT)
    # 1305 against 1309 for the same flights is not worth two purchases.
    assert [(o.total_price, len(o.tickets)) for o in results.offers] == [(925, 2), (1309, 0)]


async def test_pairs_leave_room_for_other_dates():
    there = [one_way(100 + i, f"FR{i}", "WMI", "BCN", "2027-05-08") for i in range(8)]
    back = [one_way(100 + i, f"FR{i + 50}", "BCN", "WMI", "2027-05-15") for i in range(8)]
    other = itinerary(900, "2027-05-06", "2027-05-13")
    returns = FakeTool({"itineraries": [other]}, {"itineraries": []})
    query = FLIGHT.model_copy(update={"flex_days": 3})
    results = await engine(OneWays(returns, there, back)).flights(query)
    assert results.offers[-1].total_price == 900


def test_google_link_opens_the_chosen_flight():
    """Compared with a link that was opened in a browser and showed these two flights."""
    ways = [("FR7012", "KTW", "AGP", 8), ("FR7011", "AGP", "KTW", 15)]
    outbound, inbound = [
        Segment(
            carrier="Ryanair",
            flight_number=number,
            from_airport=start,
            to_airport=end,
            departure=datetime(2027, 5, day, 10),
            arrival=datetime(2027, 5, day, 13),
        )
        for number, start, end, day in ways
    ]
    flight = FlightOffer(
        provider="google_flights",
        seller="Google Flights",
        total_price=2031,
        currency="PLN",
        url="",
        outbound=[outbound],
        inbound=[inbound],
    )
    assert google_link(flight, adults=2) == (
        "https://www.google.com/travel/flights/booking?tfs=CBwQAhpAEgoyMDI3LTA1LTA4IiAKA0tUVxIKMjAy"
        "Ny0wNS0wOBoDQUdQKgJGUjIENzAxMmoHCAESA0tUV3IHCAESA0FHUBpAEgoyMDI3LTA1LTE1IiAKA0FHUBIKMjAyNy0w"
        "NS0xNRoDS1RXKgJGUjIENzAxMWoHCAESA0FHUHIHCAESA0tUV0ABQAFIAXABmAEB&hl=pl&gl=pl&curr=PLN"
    )


@pytest.mark.parametrize(
    ("hint", "centre", "shown"),
    [
        ("Barcelona, 14,5 km do: Centrum", None, "Barcelona, 1,3 km od centrum"),
        ("14,5 km do: Centrum miasta", None, "1,3 km od centrum"),
        ("0,5 km do: Plac targowy", None, "0,5 km do: Plac targowy, 1,3 km od centrum"),
        ("Arona, 6,2 km do: Centrum", "Los Cristianos", "Arona, 1,3 km od: Los Cristianos"),
        (None, None, "1,3 km od centrum"),
    ],
)
def test_card_and_agent_give_the_same_distance(hint, centre, shown):
    place = replace(BARCELONA, centre=centre)
    offer = stay(1500, 8.2).model_copy(update={"location_hint": hint, "centre_m": 1310})
    assert _location(offer, place) == shown


async def test_points_around_lie_a_few_kilometres_from_the_centre():
    points = await engine(FakeTool()).points_around("Barcelona")
    centre = (BARCELONA.latitude, BARCELONA.longitude)
    assert [round(distance(centre, p) / 1000) for p in points] == [3, 3, 3, 3]
