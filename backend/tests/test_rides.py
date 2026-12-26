"""Ways between the stops of a route: what each source says and how the answers come together."""

from datetime import date, datetime
from decimal import Decimal

import pytest

from app.search.places import Place
from app.search.providers.base import ProviderError
from app.search.providers.ferryhopper import Ferries, choose_place
from app.search.providers.rome2rio import Rome2Rio
from app.search.providers.virail import Virail
from app.search.rides import RideSearch
from app.search.schemas import RideOffer, RideQuery
from tests.conftest import FakeTool, load

OSLO = Place("Oslo", "Norway", 59.91, 10.75)
COPENHAGEN = Place("Copenhagen", "Denmark", 55.68, 12.57)
GOTHENBURG = Place("Gothenburg", "Sweden", 57.71, 11.97)
QUERY = RideQuery(start="Oslo", end="Kopenhaga", day=date(2027, 5, 14), adults=2)
WAYS = {
    "available_routes": [
        {"name": "Train to Oslo Airport, Gardermoen, fly", "duration": 242, "carriers": ["SAS"]},
        {"name": "Train", "duration": 418, "carriers": ["Snälltåget"]},
        {"name": "Night train", "duration": 700, "carriers": ["SJ"]},
        {"name": "Train, car ferry", "duration": 1050, "carriers": ["DFDS"]},
        {"name": "Rideshare", "duration": 400, "carriers": []},
        {"name": "Drive", "duration": 400, "carriers": []},
    ]
}


class FakeRates:
    async def in_pln(self, currency: str) -> Decimal:
        return Decimal(4)


class Places:
    async def resolve(self, text: str) -> Place:
        return {"Oslo": OSLO, "Kopenhaga": COPENHAGEN, "Göteborg": GOTHENBURG}[text]


class NoFlights:
    async def search(self, query, start, end):
        return [], []


def cabin(kind: str, capacity: int, cents: int, category: str = "CABIN") -> dict:
    return {
        "type": kind,
        "expectedPrice": {"totalPriceInCents": cents},
        "classAnalysis": {"capacity": capacity, "category": category},
    }


async def test_each_means_of_transport_is_taken_once():
    tool = FakeTool(WAYS)
    source = Rome2Rio(tool)
    ways = await source.ways(OSLO, COPENHAGEN)
    assert [(w.mode, w.minutes) for w in ways] == [
        ("plane", 242),
        ("train", 418),
        ("ferry", 1050),
        ("car", 400),
    ]
    assert await source.ways(OSLO, COPENHAGEN) == ways  # the second answer is remembered
    assert len(tool.calls) == 1


async def test_ferry_has_the_price_of_the_whole_group_and_a_night_on_board():
    tool = FakeTool(
        load("ferryhopper_oslo_copenhagen.json"),
        {"totalPriceInCents": 7000},
        {"deepLink": "https://www.ferryhopper.com/x"},
    )
    [ferry] = await Ferries(tool, FakeRates()).search(QUERY, OSLO, COPENHAGEN)
    assert (ferry.mode, ferry.total_price, ferry.price_known) == ("ferry", 280, True)
    # The Z at the end of their hours is not UTC, so nothing is moved.
    assert ferry.departure == datetime(2027, 5, 14, 16, 30)
    assert (ferry.nights, ferry.minutes) == (1, 1050)
    [choice] = tool.calls[1]["trips"]
    assert {s["classAbbreviation"] for s in choice["accommodationSelections"]} == {"E42"}
    assert len(tool.calls[1]["passengers"]) == 2


async def test_ferry_between_other_towns_is_refused():
    """Asked about Oslo and Bergen, the source once answered with Naples and Sorrento."""
    tool = FakeTool(load("ferryhopper_oslo_copenhagen.json"))
    assert await Ferries(tool, FakeRates()).search(QUERY, OSLO, GOTHENBURG) == []
    nothing = FakeTool(ProviderError("search_ferry_trips odrzuca pytanie: NO_ROUTE_FOUND"))
    assert await Ferries(nothing, FakeRates()).search(QUERY, OSLO, GOTHENBURG) == []


def test_place_on_a_ferry_fits_the_group_and_the_time_of_day():
    options = [
        cabin("A_HANDICAP2", 2, 100),
        cabin("A4", 4, 3000),
        cabin("A2", 2, 4000),
        cabin("SEAT", 1, 2500, "SEAT"),
    ]
    assert choose_place(options, 2, overnight=True)["type"] == "A2"
    assert choose_place(options, 4, overnight=True)["type"] == "A4"
    assert choose_place(options, 2, overnight=False)["type"] == "SEAT"
    assert choose_place(options, 3, overnight=True)["type"] == "SEAT"  # no cabin they can fill


async def test_tickets_are_in_zloty_with_local_hours_and_the_source_gets_a_rest():
    query = RideQuery(start="Göteborg", end="Oslo", day=date(2027, 2, 15), adults=2)
    tool = FakeTool(load("virail_gothenburg_oslo.json"), ProviderError("nie odpowiada"))
    source = Virail(tool, FakeRates())
    found = await source.search(query, GOTHENBURG, OSLO)
    bus = next(o for o in found if o.seller == "FlixBus")
    assert (bus.mode, bus.total_price) == ("bus", Decimal("113.48"))
    assert bus.departure == datetime(2027, 2, 15, 14, 25)
    assert "train" in {o.mode for o in found}
    assert await source.search(query, GOTHENBURG, OSLO) == found
    for _ in range(2):
        with pytest.raises(ProviderError):
            await source.search(QUERY, OSLO, COPENHAGEN)
    assert len(tool.calls) == 2  # after a failure it is left alone for some time


async def test_prices_and_times_come_together():
    ferry = FakeTool(
        load("ferryhopper_oslo_copenhagen.json"),
        {"totalPriceInCents": 7000},
        {"deepLink": "https://www.ferryhopper.com/x"},
    )
    broken = Virail(FakeTool(ProviderError("nie odpowiada")), FakeRates())
    rides = RideSearch(
        Places(), NoFlights(), Rome2Rio(FakeTool(WAYS)), broken, Ferries(ferry, FakeRates())
    )
    found = {r.mode: r for r in await rides.search(QUERY)}
    assert found["ferry"].price_known and found["ferry"].provider == "ferryhopper"
    train = found["train"]
    assert (train.minutes, train.seller, train.price_known) == (418, "Snälltåget", False)
    assert train.url == "https://www.rome2rio.com/map/Oslo%2C%20Norway/Copenhagen%2C%20Denmark"
    # Known to the code only, to put the ways in order.
    assert train.total_price == 0 and 300 < train.likely_price < 600


async def test_without_any_source_there_is_still_the_road():
    [car] = await RideSearch(Places(), NoFlights()).search(QUERY)
    assert (car.mode, car.price_known) == ("car", False)
    assert 480 < car.minutes < 620


def test_coming_after_midnight_still_needs_a_bed():
    ride = RideOffer(
        provider="virail",
        seller="FlixBus",
        total_price=100,
        currency="PLN",
        url="https://x",
        mode="bus",
        start="a",
        end="b",
        day=date(2027, 5, 14),
        minutes=305,
        departure=datetime(2027, 5, 14, 20, 35),
        arrival=datetime(2027, 5, 15, 1, 40),
    )
    assert ride.nights == 0
    assert ride.model_copy(update={"arrival": datetime(2027, 5, 15, 6)}).nights == 1
