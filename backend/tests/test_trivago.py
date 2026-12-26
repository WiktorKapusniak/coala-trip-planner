from datetime import date
from decimal import Decimal

import pytest

from app.search.places import Place
from app.search.providers.base import PlaceError, ProviderError
from app.search.providers.trivago import MAX_ROUNDS, TrivagoStays, parse_price, read_type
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
    tool = FakeTool(load("trivago_barcelona.json"), *[NOTHING] * 4)
    offers, confirmed = await TrivagoStays(tool).search(query(), BARCELONA)
    offer = next(o for o in offers if o.name == "SM Hotel Teatre Auditori")
    assert (offer.seller, offer.total_price) == ("lastminute.com", Decimal(5451))
    assert [p.seller for p in offer.other_prices] == ["Agoda", "Strona hotelu"]
    assert confirmed


async def test_keeps_asking_for_cheaper_until_there_is_nothing():
    tool = FakeTool(
        {"accommodations": [hotel("a", 5451)]},
        *[NOTHING] * 3,
        {"accommodations": [hotel("b", 2669)]},
        NOTHING,
    )
    offers, confirmed = await TrivagoStays(tool).search(query(), BARCELONA)
    assert [c.get("price_range", {}).get("maxPrice") for c in tool.calls] == [
        # Together: any price and a guess for two people and seven nights, both also about flats.
        *(None, None, 2100, 2100),
        *(5450, 2668),
    ]
    assert min(o.total_price for o in offers) == 2669
    assert confirmed


async def test_stops_after_a_few_rounds_and_says_so():
    tool = FakeTool(*({"accommodations": [hotel(str(i), 900 - i * 10)]} for i in range(20)))
    _, confirmed = await TrivagoStays(tool).search(query(), BARCELONA)
    assert len(tool.calls) == MAX_ROUNDS + 3
    assert not confirmed


async def test_other_errors_are_not_taken_for_an_empty_answer():
    with pytest.raises(ProviderError):
        await TrivagoStays(FakeTool({"error": "Internal error"}, *[NOTHING] * 3)).search(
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
        *[NOTHING] * 4,
    )
    offers, _ = await TrivagoStays(tool).search(query(), BARCELONA)
    assert [o.name for o in offers] == ["b"]


async def test_stars_filter_covers_every_higher_class():
    tool = FakeTool(*[NOTHING] * 4)
    await TrivagoStays(tool).search(query(min_stars=4), BARCELONA)
    assert tool.calls[0]["hotel_rating"] == {"4star": True, "5star": True}


async def test_adds_flats_from_the_question_about_kitchens():
    tool = FakeTool(
        {"accommodations": [hotel("a", 900)]},
        {"accommodations": [hotel("flat", 700), hotel("a", 950)]},
        *[NOTHING] * 3,
    )
    offers, _ = await TrivagoStays(tool).search(query(), BARCELONA)
    assert [c.get("filters") for c in tool.calls[:4]] == [
        *(None, {"kitchen": True}),
        *(None, {"kitchen": True}),
    ]
    assert {o.name: o.total_price for o in offers} == {"a": 900, "flat": 700}
    assert tool.calls[4]["price_range"]["maxPrice"] == 699


async def test_flats_only_add_so_their_failure_changes_nothing():
    down = ProviderError("Trivago is down")
    tool = FakeTool({"accommodations": [hotel("a", 900)]}, down, down, down, NOTHING)
    offers, confirmed = await TrivagoStays(tool).search(query(), BARCELONA)
    assert [o.name for o in offers] == ["a"]
    assert confirmed


@pytest.mark.parametrize(
    ("slug", "kind"),
    [
        ("ca%C5%82y-dom-apartament-casa-del-mar-mombasa", "apartment"),
        ("hostel-schronisko-tamni-bangkok", "hostel"),
        ("aparthotel-lux-11-berlin-mitte", "aparthotel"),
        ("pensjonat-b-b-sacconi-palace-suite-roma-mentana", "guesthouse"),
        ("hotel-lotus-mombasa", "hotel"),
        ("cityblue-creekside-hotel-suites-mombasa", None),
    ],
)
def test_reads_the_kind_of_stay_from_the_link(slug, kind):
    assert read_type(f"https://www.trivago.pl/pl/lm/{slug}?cip=1") == kind


def test_single_rooms_are_not_called_flats():
    link = "https://www.trivago.pl/pl/lm/cały-dom-apartament-x-malaga?cip=1"
    assert read_type(link, "Habitaciones Gran Via") is None
    assert read_type(link, "1-room apartment") == "apartment"
    assert read_type("https://www.trivago.pl/pl/lm/sun-hotel-malaga?cip=1", "Sun Hotel") == "hotel"


async def test_a_cabin_on_a_ferry_is_not_a_place_to_stay():
    sails = "Go Nordic Cruiseline Ferry - Oslo to Copenhagen"
    tool = FakeTool(
        {"accommodations": [hotel(sails, 100), hotel("Ferry Inn", 300)]}, *[NOTHING] * 4
    )
    offers, _ = await TrivagoStays(tool).search(query(), BARCELONA)
    assert [o.name for o in offers] == ["Ferry Inn"]
