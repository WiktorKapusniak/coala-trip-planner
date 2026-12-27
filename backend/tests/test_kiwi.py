import asyncio
from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.search import breaker
from app.search.places import Place
from app.search.providers import kiwi
from app.search.providers.base import ProviderError
from app.search.providers.kiwi import KiwiFlights, build_arguments, spread_bags
from app.search.schemas import FlightQuery
from tests.conftest import BARCELONA, WARSAW, FakeTool, load


def query(**changes) -> FlightQuery:
    values = {
        "origins": ["Warszawa"],
        "destination": "Barcelona",
        "departure_date": date(2027, 5, 8),
        "return_date": date(2027, 5, 15),
    }
    return FlightQuery(**(values | changes))


REFUSED = {"error": "Something went wrong."}


@pytest.fixture
def no_pauses(monkeypatch):
    monkeypatch.setattr(kiwi, "PAUSES", (0, 0))


async def test_asks_again_when_kiwi_refuses_for_a_moment(no_pauses):
    tool = FakeTool(REFUSED, load("kiwi_warsaw_barcelona.json"))
    offers, _ = await KiwiFlights(tool).search(query(), WARSAW, BARCELONA)
    assert len(offers) == 3 and len(tool.calls) == 2


async def test_gives_up_after_the_third_refusal(no_pauses, caplog):
    tool = FakeTool(REFUSED, REFUSED, REFUSED)
    with pytest.raises(ProviderError, match="Something went wrong"):
        await KiwiFlights(tool).search(query(), WARSAW, BARCELONA)
    assert len(tool.calls) == 3
    assert "Warsaw - Barcelona" in caplog.text


async def test_the_same_question_at_the_same_moment_is_asked_once():
    tool = FakeTool(load("kiwi_warsaw_barcelona.json"))
    source = KiwiFlights(tool)
    asked = [source.search(query(), WARSAW, BARCELONA) for _ in range(3)]
    first, *others = await asyncio.gather(*asked)
    assert len(tool.calls) == 1 and len(first[0]) == 3
    assert [len(offers) for offers, _ in others] == [3, 3]


async def test_remembers_answers_for_a_few_minutes():
    tool = FakeTool(load("kiwi_warsaw_barcelona.json"))
    source = KiwiFlights(tool)
    (first, _), (again, _) = [await source.search(query(), WARSAW, BARCELONA) for _ in range(2)]
    assert len(tool.calls) == 1
    assert again[0].checked_at == first[0].checked_at


async def test_never_asks_many_questions_at_once():
    running = most = 0

    async def tool(*_):
        nonlocal running, most
        running += 1
        most = max(most, running)
        await asyncio.sleep(0.001)
        running -= 1
        return {"itineraries": []}

    source = KiwiFlights(tool)
    asked = [query(adults=n % 8 + 1, max_stops=n % 4) for n in range(40)]
    await asyncio.gather(*(source.search(q, WARSAW, BARCELONA) for q in asked))
    assert most == kiwi.AT_ONCE


async def test_leaves_kiwi_alone_after_failures_in_a_row(monkeypatch):
    now = 1000.0
    monkeypatch.setattr(breaker.time, "monotonic", lambda: now)
    tool = FakeTool(*[ProviderError("403")] * 4, load("kiwi_warsaw_barcelona.json"))
    source = KiwiFlights(tool)

    async def ask() -> int:
        return len((await source.search(query(), WARSAW, BARCELONA))[0])

    for _ in range(3):
        with pytest.raises(ProviderError, match="403"):
            await ask()
    for _ in range(5):
        with pytest.raises(ProviderError, match="chwilowo nie odpowiada"):
            await ask()
    assert len(tool.calls) == 3
    now += kiwi.BREAK_SECONDS + 1
    with pytest.raises(ProviderError, match="403"):
        await ask()
    # The next break is longer.
    now += kiwi.BREAK_SECONDS + 1
    with pytest.raises(ProviderError, match="chwilowo nie odpowiada"):
        await ask()
    now += kiwi.BREAK_SECONDS
    assert await ask() == 3


async def test_reads_a_real_answer():
    offers, warnings = await KiwiFlights(FakeTool(load("kiwi_warsaw_barcelona.json"))).search(
        query(), WARSAW, BARCELONA
    )
    assert not warnings
    assert len(offers) == 3
    assert offers[0].total_price > 0
    assert offers[0].url.startswith("https://kiwi.com/")
    assert offers[0].outbound[0].to_airport == "BCN"
    assert offers[0].inbound[0].from_airport == "BCN"


async def test_drops_offers_to_a_wrong_city():
    """Kiwi once read "Rzym" as Tobago and returned flights for 5404 zł."""
    offers, warnings = await KiwiFlights(FakeTool(load("kiwi_warsaw_barcelona.json"))).search(
        query(), WARSAW, Place("Rome", "Italy", 41.9, 12.5)
    )
    assert offers == []
    assert "odrzucone oferty: 3" in warnings[0]


def test_flexible_dates_keep_the_length_of_the_stay():
    arguments = build_arguments(query(flex_days=3), WARSAW, BARCELONA)
    assert (arguments["departureDate"], arguments["departureDateTo"]) == (
        "05/05/2027",
        "11/05/2027",
    )
    assert (arguments["returnDate"], arguments["returnDateTo"]) == ("12/05/2027", "18/05/2027")
    assert arguments["nights_in_dst_from"] == arguments["nights_in_dst_to"] == 7


def test_one_way_has_no_return():
    arguments = build_arguments(query(return_date=None), WARSAW, BARCELONA)
    assert "returnDate" not in arguments
    assert "nights_in_dst_from" not in arguments


def test_bags_are_shared_between_adults():
    assert spread_bags(3, 2) == [2, 1]
    assert build_arguments(query(adults=2, cabin_bags=1), WARSAW, BARCELONA)[
        "adults_hand_bags"
    ] == [1, 0]


async def test_rounds_prices_to_cents():
    answer = load("kiwi_warsaw_barcelona.json")
    answer["itineraries"][0]["price"] = 921.403661
    offers, _ = await KiwiFlights(FakeTool(answer)).search(query(), WARSAW, BARCELONA)
    assert offers[0].total_price == Decimal("921.40")


@pytest.mark.parametrize(
    "changes",
    [
        {"departure_date": date(2026, 12, 1)},
        {"return_date": date(2027, 5, 8)},
        {"cabin_bags": 2},
        {"adults": 8, "children": 2},
    ],
)
def test_rejects_impossible_questions(changes):
    with pytest.raises(ValidationError):
        query(**changes)


def test_exact_dates_do_not_limit_nights():
    """Warsaw–Tokyo lands the next day, so "7 nights" would hide every flight."""
    assert "nights_in_dst_from" not in build_arguments(query(), WARSAW, BARCELONA)


async def test_return_from_another_city_is_dropped():
    answer = load("kiwi_warsaw_barcelona.json")
    whole = len(answer["itineraries"])
    answer["itineraries"][0]["inbound"]["segments"][0]["fromCity"] = "Girona"
    offers, warnings = await KiwiFlights(FakeTool(answer)).search(query(), WARSAW, BARCELONA)
    assert (len(offers), warnings) == (whole - 1, [])
