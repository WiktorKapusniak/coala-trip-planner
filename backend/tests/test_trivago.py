from datetime import date
from decimal import Decimal

import pytest

from app.search.places import Place
from app.search.providers.base import PlaceError, ProviderError
from app.search.providers.trivago import MAX_ROUNDS, TrivagoStays, parse_price
from app.search.schemas import StayQuery
from tests.conftest import BARCELONA, FakeTool, load

NOTHING = {"error": "No accommodations found"}


def query(**changes) -> StayQuery:
    values = {
        "destination": "Barcelona",
        "check_in": date(2027, 5, 8),
        "check_out": date(2027, 5, 15),
    }
    return StayQuery(**(values | changes))


def hotel(key: str, price: int) -> dict:
    deal = {
        "advertiser": "Agoda",
        "price_per_stay": f"{price} zł",
        "currency": "PLN",
        "deal_url": "https://www.trivago.pl/x",
    }
    return {"accommodation_id": key, "accommodation_name": key, "deals": [deal]}


async def test_picks_the_cheapest_deal_not_the_first():
    tool = FakeTool(load("trivago_barcelona.json"), NOTHING, NOTHING)
    offers, confirmed = await TrivagoStays(tool).search(query(), BARCELONA)
    offer = next(o for o in offers if o.name == "SM Hotel Teatre Auditori")
    assert (offer.seller, offer.total_price) == ("lastminute.com", Decimal(5451))
    assert [p.seller for p in offer.other_prices] == ["Agoda", "Strona hotelu"]
    assert confirmed


async def test_keeps_asking_for_cheaper_until_there_is_nothing():
    tool = FakeTool(
        {"accommodations": [hotel("a", 5451)]},
        NOTHING,
        {"accommodations": [hotel("b", 2669)]},
        NOTHING,
    )
    offers, confirmed = await TrivagoStays(tool).search(query(), BARCELONA)
    assert [c.get("price_range", {}).get("maxPrice") for c in tool.calls] == [
        *(None, 2100),  # together: any price, and a guess for two people and seven nights
        *(5450, 2668),
    ]
    assert min(o.total_price for o in offers) == 2669
    assert confirmed


async def test_stops_after_a_few_rounds_and_says_so():
    tool = FakeTool(*({"accommodations": [hotel(str(i), 900 - i * 10)]} for i in range(20)))
    _, confirmed = await TrivagoStays(tool).search(query(), BARCELONA)
    assert len(tool.calls) == MAX_ROUNDS + 1
    assert not confirmed


async def test_other_errors_are_not_taken_for_an_empty_answer():
    with pytest.raises(ProviderError):
        await TrivagoStays(FakeTool({"error": "Internal error"}, NOTHING)).search(
            query(), BARCELONA
        )


async def test_needs_a_city():
    with pytest.raises(PlaceError):
        await TrivagoStays(FakeTool()).search(query(), Place("BCN"))


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("6\xa0282\xa0zł", "6282"),
        ("897 zł", "897"),
        ("€1,234", "1234"),
        ("1.234,50 €", "1234.50"),
        ("£99.9", "99.9"),
    ],
)
def test_reads_prices(text, value):
    assert parse_price(text) == Decimal(value)


def test_unreadable_price_is_an_error():
    with pytest.raises(ProviderError):
        parse_price("sprawdź cenę")


async def test_skips_places_for_one_sex_only():
    tool = FakeTool(
        {"accommodations": [hotel("Rest House (Male Only)", 100), hotel("b", 300)]},
        *(NOTHING, NOTHING),
    )
    offers, _ = await TrivagoStays(tool).search(query(), BARCELONA)
    assert [o.name for o in offers] == ["b"]


async def test_stars_filter_covers_every_higher_class():
    tool = FakeTool(NOTHING, NOTHING)
    await TrivagoStays(tool).search(query(min_stars=4), BARCELONA)
    assert tool.calls[0]["hotel_rating"] == {"4star": True, "5star": True}
