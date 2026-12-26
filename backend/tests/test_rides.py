"""Ways between the stops of a route: what each source says and how the answers come together."""

import asyncio
import copy
from datetime import date, datetime
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import delete

from app.db import SessionFactory, engine
from app.models import KnownWays
from app.search.places import Place
from app.search.providers.base import ProviderError
from app.search.providers.ferryhopper import Ferries, choose_place
from app.search.providers.google_ways import GoogleWays, best_ways, parse, usual_morning
from app.search.providers.virail import Virail
from app.search.rides import RideSearch
from app.search.schemas import RideOffer, RideQuery
from tests.conftest import FakeTool, load

OSLO = Place("Oslo", "Norway", 59.91, 10.75)
COPENHAGEN = Place("Copenhagen", "Denmark", 55.68, 12.57)
GOTHENBURG = Place("Gothenburg", "Sweden", 57.71, 11.97)
QUERY = RideQuery(start="Oslo", end="Kopenhaga", day=date(2027, 5, 14), adults=2)
BERGEN = Place("Bergen", "Norway", 60.39, 5.32)
TROMSO = Place("Tromsø", "Norway", 69.65, 18.96)
WAYS = load("google_ways.json")


class FakeRates:
    async def in_pln(self, currency: str) -> Decimal:
        return Decimal(4)


class Places:
    async def resolve(self, text: str) -> Place:
        return {
            "Oslo": OSLO,
            "Kopenhaga": COPENHAGEN,
            "Göteborg": GOTHENBURG,
            "Bergen": BERGEN,
            "Tromsø": TROMSO,
        }[text]


class Google:
    """Answers as SerpApi does and counts the questions."""

    def __init__(self, directions: list | None, left: int = 190) -> None:
        self.directions, self.left, self.asked = directions, left, []

    async def get(self, url, params):
        if "account" in url:
            return httpx.Response(200, json={"total_searches_left": self.left})
        self.asked.append(params)
        if self.directions is None:
            return httpx.Response(200, json={"error": "Google hasn't returned any results."})
        return httpx.Response(200, json={"directions": self.directions})


@pytest.fixture
async def sessions(database):
    async with SessionFactory() as session:
        await session.execute(delete(KnownWays))
        await session.commit()
    yield SessionFactory
    await engine.dispose()


class NoFlights:
    async def search(self, query, start, end):
        return [], []


def cabin(kind: str, capacity: int, cents: int, category: str = "CABIN") -> dict:
    return {
        "type": kind,
        "expectedPrice": {"totalPriceInCents": cents},
        "classAnalysis": {"capacity": capacity, "category": category},
    }


def test_reads_trains_from_google_maps():
    [train] = best_ways(WAYS["oslo_bergen"], "public")
    # From door to door, and the day train rather than the longer night one.
    assert (train.mode, train.minutes, train.carriers, train.changes) == ("train", 410, ["Vy"], 0)
    assert train.url == "https://www.vy.no/"
    [change] = best_ways(WAYS["copenhagen_stockholm"], "public")
    assert (change.changes, change.carriers) == (1, ["Øresundståg", "Snälltåget"])
    assert change.url is None  # two tickets, so no single page sells them
    assert [(w.mode, w.minutes) for w in best_ways(WAYS["drive"], "car")] == [("car", 430)]


def test_nobody_runs_between_trains_in_four_minutes():
    tight, direct = WAYS["venice_rome"]
    assert parse(tight) is None
    assert parse(direct).changes == 0


def test_bus_among_the_answers_is_not_called_a_train():
    way = copy.deepcopy(WAYS["oslo_bergen"][0])
    way["trips"][1] |= {"title": "NW431", "icon": "https://maps.gstatic.com/x/bus2.svg"}
    assert parse(way).mode == "bus"


def test_asks_about_a_usual_working_day():
    for day in range(1, 8):
        asked = usual_morning(datetime(2026, 12, day, 15))
        assert asked.weekday() == 1 and 7 <= (asked.date() - date(2026, 12, day)).days < 14


async def test_two_towns_cost_one_question(sessions):
    google = Google(WAYS["oslo_bergen"])
    source = GoogleWays(google, "key", sessions)
    first, back = await asyncio.gather(source.ways(OSLO, BERGEN), source.ways(BERGEN, OSLO))
    later = await GoogleWays(google, "key", sessions).ways(OSLO, BERGEN)  # after a restart
    assert first == back == later and len(google.asked) == 1
    assert await source.ways(OSLO, Place("Tokio", "Japan", 35.68, 139.69)) == []
    nothing = Google(None)
    source = GoogleWays(nothing, "key", sessions)
    assert [await source.ways(GOTHENBURG, OSLO) for _ in range(2)] == [[], []]
    assert len(nothing.asked) == 1


async def test_strange_answer_does_not_stop_the_search(sessions):
    strange = [{"travel_mode": "Transit", "trips": [{"travel_mode": "Transit"}]}]
    ways = GoogleWays(Google(strange), "key", sessions)
    offers, silent = await RideSearch(Places(), NoFlights(), ways).search(QUERY)
    assert offers and silent == ["Nie udało się sprawdzić pociągów: Oslo – Kopenhaga"]


async def test_last_questions_of_the_month_are_left_for_flights(sessions):
    google = Google(WAYS["oslo_bergen"], left=50)
    with pytest.raises(ProviderError, match="limit"):
        await GoogleWays(google, "key", sessions).ways(OSLO, COPENHAGEN)
    assert google.asked == []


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


async def test_town_without_a_known_port_has_no_ferry():
    unknown = FakeTool(ProviderError("search_ferry_trips odrzuca pytanie: PORT_NOT_FOUND: Leg 1"))
    rides = RideSearch(Places(), NoFlights(), ferries=Ferries(unknown, FakeRates()))
    _, silent = await rides.search(QUERY)
    assert len(unknown.calls) == 1 and silent == []


@pytest.mark.parametrize(("end", "stops"), [("Tromsø", [0, 1]), ("Kopenhaga", [0])])
async def test_flight_with_a_change_is_for_a_long_way(end, stops):
    """Stockholm to Tromsø once came with nothing but a train of 23 hours."""

    class Flights:
        def __init__(self):
            self.asked = []

        async def search(self, query, *_):
            self.asked.append(query.max_stops)
            return [], []

    flights = Flights()
    await RideSearch(Places(), flights).search(QUERY.model_copy(update={"end": end}))
    assert flights.asked == stops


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


async def test_prices_and_times_come_together(sessions):
    ferry = FakeTool(
        load("ferryhopper_oslo_copenhagen.json"),
        {"totalPriceInCents": 7000},
        {"deepLink": "https://www.ferryhopper.com/x"},
    )
    broken = Virail(FakeTool(ProviderError("nie odpowiada")), FakeRates())
    ways = GoogleWays(Google(WAYS["copenhagen_stockholm"]), "key", sessions)
    rides = RideSearch(Places(), NoFlights(), ways, broken, Ferries(ferry, FakeRates()))
    offers, silent = await rides.search(QUERY)
    found = {r.mode: r for r in offers}
    assert set(found) == {"ferry", "train"}  # a guess about the road would only be in the way
    assert found["ferry"].price_known and found["ferry"].provider == "ferryhopper"
    train = found["train"]
    assert (train.minutes, train.price_known, train.changes) == (380, False, 1)
    assert train.url.startswith("https://www.google.com/maps/dir/?api=1&origin=Oslo%2C+Norway")
    # Known to the code only, to put the ways in order.
    assert train.total_price == 0 and 300 < train.likely_price < 600
    assert silent == ["Nie udało się sprawdzić autobusów i cen pociągów: Oslo – Kopenhaga"]


async def test_buses_are_asked_about_in_a_rough_search_only_without_trains(sessions):
    query = RideQuery(start="Göteborg", end="Oslo", day=date(2027, 2, 15), adults=2)
    for trains, asked in ((WAYS["oslo_bergen"], 0), (None, 1)):
        async with sessions() as session:
            await session.execute(delete(KnownWays))
            await session.commit()
        tool = FakeTool(load("virail_gothenburg_oslo.json"))
        ways = GoogleWays(Google(trains), "key", sessions)
        rides = RideSearch(Places(), NoFlights(), ways, Virail(tool, FakeRates()))
        offers, _ = await rides.search(query, quick=True)
        assert len(tool.calls) == asked and offers


async def test_drivers_get_the_real_time_and_others_a_guess_as_the_last_resort(sessions):
    [car], _ = await RideSearch(Places(), NoFlights()).search(QUERY)
    assert (car.mode, car.price_known, car.provider) == ("car", False, "estimate")
    assert 480 < car.minutes < 620
    ways = GoogleWays(Google(WAYS["drive"]), "key", sessions)
    query = RideQuery(start="Oslo", end="Bergen", day=date(2027, 5, 9), by_car=True)
    [car], _ = await RideSearch(Places(), NoFlights(), ways).search(query)
    assert (car.minutes, car.provider) == (430, "google_maps")
    assert "travelmode=driving" in car.url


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
