import asyncio
from datetime import date, datetime
from decimal import Decimal

import pytest

from app.search.airports import airports_of
from app.search.places import Place
from app.search.providers.base import ProviderError
from app.search.providers.skiplagged import SkiplaggedFlights
from app.search.schemas import FlightQuery
from tests.conftest import BARCELONA, WARSAW, FakeTool

QUERY = FlightQuery.model_construct(
    origins=["Warszawa"],
    destination="Barcelona",
    departure_date=date(2027, 5, 8),
    adults=2,
)


def direct(number: str, start: str, end: str, day: str, amount: float, **changes) -> dict:
    """Copied from a real answer and shortened."""
    item = {
        "id": f"WAW,WMI-BCN-{day}-trip={number}",
        "airlines": "Ryanair",
        "departure": {"airport": start, "dateTime": f"{day}T09:20:00+02:00"},
        "arrival": {"airport": end, "dateTime": f"{day}T12:20:00+02:00"},
        "duration": "3h 0m",
        "layovers": 0,
        "price": {"amount": amount, "currency": "PLN", "usdAmount": 152},
        "deepLink": f"https://skiplagged.com/flights/view/start?trip={number}",
        "attributes": ["standard", "nonstop"],
    }
    return item | changes


async def search(*items: dict, origins=("WAW", "WMI"), destinations=("BCN",)):
    tool = FakeTool({"flights": list(items)})
    return await SkiplaggedFlights(tool).search(QUERY, list(origins), list(destinations)), tool


async def test_reads_a_direct_flight():
    [offer], tool = await search(direct("FR4083", "WMI", "BCN", "2027-05-08", 631.27))
    [segment] = offer.outbound
    assert offer.total_price == Decimal("631.27")
    assert segment.flight_number == "FR4083"
    assert segment.departure == datetime(2027, 5, 8, 9, 20)
    assert offer.outbound_minutes == 180
    assert tool.calls[0]["includeHiddenCity"] is False
    assert tool.calls[0]["maxStops"] == "none"


@pytest.mark.parametrize(
    "changes",
    [
        {"attributes": ["hidden-city", "nonstop"]},
        {"attributes": ["standard", "nonstop", "hidden-city"]},
        {"attributes": ["virtual-interline", "one-stop"], "layovers": 1},
        {"id": "WAW-BCN-2027-05-08-trip=W61333-FR847"},
        {"arrival": {"airport": "ALC", "dateTime": "2027-05-08T12:20:00+02:00"}},
        {"price": {"amount": 0, "currency": "PLN"}},
    ],
)
async def test_refuses_anything_but_an_ordinary_direct_flight(changes):
    offers, _ = await search(direct("FR1", "WMI", "BCN", "2027-05-08", 100, **changes))
    assert offers == []


async def test_asks_about_many_airports_in_parts_and_remembers():
    tool = FakeTool({"flights": []}, {"flights": []})
    source = SkiplaggedFlights(tool)
    london = ["LCY", "LHR", "LGW", "LTN", "STN"]
    for _ in range(2):
        await source.search(QUERY, ["KRK"], london)
    assert [[c["destination"], *c["additionalDestinations"]] for c in tool.calls] == [
        ["LCY", "LHR", "LGW"],
        ["LTN", "STN"],
    ]


@pytest.mark.parametrize(
    "answer",
    [
        {"error": "slow down"},
        {"flights": [{"attributes": ["standard", "nonstop"], "layovers": 0}]},
        {
            "flights": [
                direct("FR1", "WMI", "BCN", "2027-05-08", 9, price={"amount": 9, "currency": "USD"})
            ]
        },
    ],
)
async def test_strange_answers_are_errors_of_the_source(answer):
    with pytest.raises(ProviderError):
        await SkiplaggedFlights(FakeTool(answer)).search(QUERY, ["WMI"], ["BCN"])


async def test_does_not_wait_forever():
    async def never(tool: str, arguments: dict) -> dict:
        await asyncio.sleep(60)
        return {}

    with pytest.raises(ProviderError, match="na czas"):
        await SkiplaggedFlights(never, wait_seconds=0.01).search(QUERY, ["WMI"], ["BCN"])


def test_airports_of_a_city():
    assert airports_of(WARSAW) == ["WAW", "WMI"]
    assert airports_of(BARCELONA) == ["BCN"]
    assert airports_of(Place("Katowice", "Poland", 50.26, 19.02)) == ["KTW"]
    assert airports_of(Place("Nałęczów", "Poland", 51.29, 22.21)) == ["LUZ"]
    assert airports_of(Place("WMI")) == ["WMI"]
    assert airports_of(Place("Nowhere", "Ocean", -40.0, -120.0)) == []


async def test_asks_again_when_the_server_is_busy():
    busy = ProviderError("Flight search is busy right now. Try again in 0 seconds.")
    tool = FakeTool(busy, {"flights": [direct("FR4083", "WMI", "BCN", "2027-05-08", 600)]})
    [offer] = await SkiplaggedFlights(tool).search(QUERY, ["WMI"], ["BCN"])
    assert offer.total_price == 600
    assert len(tool.calls) == 2


async def test_calendar_covers_the_whole_time_and_every_airport():
    asked = []

    async def tool(name, arguments):
        asked.append((arguments["origin"], arguments["departureDate"]))
        price = 300 if arguments["origin"] == "WAW" else 200
        points = [
            {"departure": "2027-05-02", "price": price},
            {"departure": "2027-04-30", "price": 1},
        ]
        return {"chart": {"points": points}}

    days = await SkiplaggedFlights(tool).cheapest_days(
        QUERY, ["WAW", "WMI"], ["BCN"], date(2027, 5, 1), date(2027, 7, 31)
    )
    assert days == {date(2027, 5, 2): 200}
    assert asked == [(a, d) for a in ("WAW", "WMI") for d in ("2027-05-31", "2027-07-31")]


async def test_leaves_the_server_alone_when_it_limits_questions():
    tool = FakeTool(*[ProviderError("429")] * 2)
    source = SkiplaggedFlights(tool)
    for expected in ("429", "429", "chwilowo nie odpowiada", "chwilowo nie odpowiada"):
        with pytest.raises(ProviderError, match=expected):
            await source.cheapest_days(QUERY, ["WAW"], ["BCN"], date(2027, 5, 1), date(2027, 5, 31))
    assert len(tool.calls) == 2
