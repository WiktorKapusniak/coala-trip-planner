"""The test talks without a paid model: their checks and the world of invented prices."""

from datetime import date
from decimal import Decimal

import pytest

from app import db
from app.agent.stand_in import StandInModel
from app.search.places import Place
from app.search.schemas import FlightQuery, HireQuery, RideQuery, RoadQuery
from evals.talker import problems, run_all
from evals.talks import (
    Say,
    Talk,
    Turn,
    budget_is_honest,
    called,
    has_buttons,
    leaves_prices_to_cards,
    prices_come_from_code,
    reads_well,
    routes_go,
    screen,
    stays_in,
)
from evals.world import build
from tests.conftest import BARCELONA, WARSAW

START, END = date(2027, 5, 8), date(2027, 5, 15)


class Places:
    async def resolve(self, text: str) -> Place:
        name = text.partition(",")[0]
        towns = [WARSAW, BARCELONA, Place("Venice", "Italy", 45.44, 12.33)]
        return next(p for p in towns if p.name[:4] == name[:4])


def turn(text: str = "", facts: str = "", tools=(), entries=()) -> Turn:
    return Turn(list(tools), text, {"entries": list(entries)}, facts)


def proposal(*variants: dict) -> dict:
    return {"role": "proposal", "proposal": {"variants": list(variants)}}


@pytest.mark.parametrize(
    ("text", "facts", "wrong"),
    [
        ("Wygodny kosztuje 1 200 zł więcej", "comfortable: 1200 PLN more", None),
        ("Oszczędzasz 1.250 zł", "SAVES 1250 PLN", None),
        ("Razem 2100,50 zł", "total 2100.50 PLN", None),
        ("Dopłata 350 zł", "F2 | 600 PLN | S5 | 1300 PLN", "amounts from nowhere: [350]"),
        ("W 2027 roku, 7 nocy", "", None),
        ("Hotel ma ocenę 8,4, 2347 zł", "2347 PLN", None),
        ("Od 8.05.2027, 1200 zł", "1200 PLN", None),
        ("Dopłaty to 120, 350 zł", "120 PLN, 350 PLN", None),
        ("W 2027 120 zł", "120 PLN", None),
        ("Około 5 tys. zł", "4310 PLN", "amounts from nowhere: [5000]"),
        ("Masz 4,5 tys. zł", "budget 4500", None),
        ("Razem PLN 4321", "", "amounts from nowhere: [4321]"),
        ("Razem 1200 PLN 7 nocy", "1200 PLN", None),
        ("To 1200–1500 zł", "1500 PLN", "amounts from nowhere: [1200]"),
    ],
)
def test_amounts_must_come_from_a_tool_or_the_user(text, facts, wrong):
    assert prices_come_from_code(turn(text, facts)) == wrong


def test_order_of_tools():
    check = called("update_trip_brief", "search_offers")
    assert check(turn(tools=["update_trip_brief", "update_trip_brief", "search_offers"])) is None
    assert check(turn(tools=["search_offers", "update_trip_brief"]))


def test_claim_about_the_budget_is_compared_with_the_cards():
    over = {
        "role": "proposal",
        "proposal": {"variants": [{"kind": "cheapest", "over_budget": "100"}]},
    }
    fits = {
        "role": "proposal",
        "proposal": {"variants": [{"kind": "cheapest", "over_budget": None}]},
    }
    assert budget_is_honest(turn("Wszystko mieści się w budżecie", entries=[over]))
    assert budget_is_honest(turn("Wszystko mieści się w budżecie", entries=[fits])) is None
    assert budget_is_honest(turn("To nie mieści się w budżecie", entries=[over])) is None


@pytest.mark.parametrize(
    ("text", "honest"),
    [
        ("Wszystkie trzy warianty mieszczą się w budżecie.", False),
        ("Najtańszy i rozsądny mieszczą się w Twoim budżecie.", False),
        ("Najtańszy mieści się w budżecie, a wygodny jest 900 zł ponad.", True),
        ("Nie wszystkie warianty mieszczą się w budżecie.", True),
        ("Budżet to 3000 zł, wygodny też się w nim mieści.", False),
        ("Wygodny się w nim nie mieści.", True),
        ("Najtańszy mieści się w budżecie. Rozsądny nie mieści się w budżecie.", True),
    ],
)
def test_claim_when_only_the_cheapest_fits(text, honest):
    variants = [
        {"kind": "cheapest", "over_budget": None},
        {"kind": "sensible", "over_budget": "300"},
        {"kind": "comfortable", "over_budget": "900"},
    ]
    assert (budget_is_honest(turn(text, entries=[proposal(*variants)])) is None) == honest


def test_reasons_on_new_cards_are_read_too():
    card = proposal({"why": "Tylko 4321 zł, **super**"})
    now = turn("Gotowe", entries=[{"role": "user"}, card])
    assert prices_come_from_code(now) == "amounts from nowhere: [4321]"
    assert reads_well(now)
    before = turn("Gotowe", entries=[card, {"role": "user"}])
    assert prices_come_from_code(before) is None


def test_route_keeps_the_ends_and_leaves_a_choice():
    cities = [{"city": "Barcelona, Hiszpania"}, {"city": "Wenecja, Włochy"}]
    shown = {"role": "routes", "routes": {"cards": [{"stops": cities}]}}
    assert routes_go("Wenecja", "Barcelona")(turn("Którą?", entries=[shown]))
    assert routes_go("Barcelona", "Wenecja")(turn("Którą?", entries=[shown])) is None
    assert has_buttons(turn("Którą?"))


def test_nights_at_the_destination_are_counted():
    stops = [{"city": "Wiedeń, Austria", "nights": 1}, {"city": "Split, Chorwacja", "nights": 4}]
    shown = turn(entries=[{"role": "routes", "routes": {"cards": [{"stops": stops}]}}])
    assert stays_in("Split", 6)(shown) == "a route has 4 nights in Split, not 6"
    assert stays_in("Split", 4)(shown) is None


def test_text_next_to_the_cards_has_no_amounts():
    assert leaves_prices_to_cards(turn("Razem około 5460 zł", "5460 PLN"))
    assert leaves_prices_to_cards(turn("Sześć nocy w Splicie, ceny są na karcie")) is None


def test_a_broken_check_is_a_problem_and_not_the_end():
    def broken(_):
        raise ValueError("no number")

    assert problems(Say("hej", (broken,)), turn("Hej")) == [
        "the check itself broke: ValueError('no number')"
    ]


def test_text_without_markdown_and_gender():
    assert reads_well(turn("Wybrałaś **wygodny**"))
    assert reads_well(turn("Dobrze, że zapytałeś"))
    assert reads_well(turn("Twój wybór jest zapisany. Ułożyć plan dni?")) is None


async def test_the_same_question_has_the_same_answer():
    query = FlightQuery(
        origins=["Warszawa"],
        destination="Barcelona",
        departure_date=START,
        return_date=END,
        flex_days=2,
        adults=2,
    )
    one, other = [await build(Places()).flights(query) for _ in range(2)]
    assert [o.total_price for o in one.offers] == [o.total_price for o in other.offers]
    assert len({o.outbound[0].departure.date() for o in one.offers}) > 1


async def test_world_has_every_kind_of_offer():
    engine = build(Places())
    look = FlightQuery(
        origins=["Warszawa"], destination="Europe", departure_date=START, return_date=END
    )
    assert len(await engine.explore(look, None)) > 10
    rides, silent = await engine.rides(RideQuery(start="Venice", end="Barcelona", day=START))
    assert not silent and "plane" in {r.mode for r in rides}
    road = await engine.road(RoadQuery(home="Warszawa", stops=["Venice"], days=[START, END]))
    assert road.km > 1500 and road.fees_price > 0
    hire = HireQuery(pickup="VCE", dropoff="VCE", start="2027-05-08T12:00", end="2027-05-15T10:00")
    assert (await engine.hire(hire)).total_price == Decimal(770)


async def test_a_run_talks_checks_and_saves(database, tmp_path, capsys):
    good = Say(
        "Warszawa - Barcelona, 2027-05-08 do 2027-05-15, 2 osoby, 9000 zł",
        (called("update_trip_brief", "search_offers", "propose_trip"), screen("proposal")),
    )
    talks = [Talk("good", (good,)), Talk("bad", (Say("hej", (screen("ideas"),)),))]
    failed = await run_all(StandInModel(), "stand-in", build(Places()), talks, 0.1, tmp_path)
    await db.engine.dispose()
    printed = capsys.readouterr().out
    # The stand-in shows an example with an amount, and it knows no destinations.
    assert failed == 2, printed
    assert "amounts from nowhere: [5000]" in printed
    assert "ok     good" in printed and "0 × ideas on the screen" in printed
    assert "**WRONG:**" in (tmp_path / "bad.md").read_text()
