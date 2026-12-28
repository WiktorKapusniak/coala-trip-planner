"""Exact offers wait until the user has chosen the route."""

from datetime import date

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.agent.settled import choose_first, nights_on_the_way, sleep_on_the_way
from app.agent.state import Rejected, Stop, TripBrief
from app.search.providers.base import PlaceError, ProviderError
from app.search.schemas import RoadLeg, RoadOffer
from app.search.towns import Halts
from tests.test_chat import call

VENICE, BARCELONA = Stop(city="Wenecja, Włochy", nights=4), Stop(city="Barcelona", nights=5)
VIENNA = Stop(city="Wiedeń, Austria", nights=2)


def said(text: str, *more) -> dict:
    return {"messages": [HumanMessage([{"type": "text", "text": text}]), *more]}


@pytest.mark.parametrize(
    ("text", "settled"),
    [
        ("4 noce w Wenecji i 5 w Barcelonie", True),
        ("Wenecja cztery noce, potem Barcelona pięć nocy", True),
        ("Do Wenecji, a powrót z Barcelony. We wrześniu, 9 dni, dwie osoby", False),
        ("Wenecja od 4 do 9 września, 5 osób, powrót z Barcelony 5 maja", False),
        ("4 noce w Wenecji, a potem Barcelona", False),
    ],
)
def test_nights_are_settled_only_by_the_user(text, settled):
    brief = TripBrief(route=[VENICE, BARCELONA])
    assert (choose_first(said(text), brief) is None) == settled


def test_two_people_are_not_two_nights():
    brief = TripBrief(route=[VIENNA])
    assert choose_first(said("Kamperem przez Wiedeń, dwie osoby"), brief)
    assert choose_first(said("Kamperem, dwie noce w Wiedniu"), brief) is None


def test_after_a_choice_or_two_tries_the_way_is_free():
    brief = TripBrief(route=[VENICE, BARCELONA])
    shown = ToolMessage("ok", tool_call_id="1", artifact={"routes": {}})
    tries = [call("propose_routes", routes=[]) for _ in range(2)]
    assert choose_first(said("Wenecja i Barcelona", shown), brief) is None
    assert choose_first(said("Wenecja i Barcelona", tries[0], AIMessage("x")), brief)
    assert choose_first(said("Wenecja i Barcelona", *tries), brief) is None


class Halting:
    """Knows these towns on the way, or is silent."""

    def __init__(self, *rows: Halts) -> None:
        self.rows = rows

    async def halts(self, road, leg, nights, count):
        assert (nights + 1) * count <= 12
        if not self.rows:
            raise ProviderError("OpenVan nie odpowiada")
        return list(self.rows)

    async def polish_name(self, city, country):
        if city == "Nowhere":
            raise PlaceError("Nieznane miejsce")
        return {"Hungary": "Budapeszt, Węgry"}.get(country, f"{city}, {country}")


async def test_two_rows_of_checked_towns_come_with_the_refusal():
    leg = RoadLeg(start="Gdańsk", end="Split", day=date(2027, 7, 10), km=1600, minutes=1075)
    road = RoadOffer.model_construct(legs=[leg])
    brief = TripBrief(transport="car", destination="Split, Chorwacja", nights=10)
    good = Halts(["Kraków, Poland", "Budapest, Hungary"], [350, 370, 425])
    other = Halts(["Wrocław, Poland", "Vienna, Austria"], [315, 330, 455])
    # Nine hours are the most that a town may be proposed with.
    far = Halts(["Prague, Czechia", "Zagreb, Croatia"], [500, 545, 300])

    told = await sleep_on_the_way(Halting(far, good, other, good), said("Autem"), brief, road)
    assert "one night in every town of its line below" in told
    assert told.splitlines()[1:] == [
        "The code has checked these drives:",
        "Kraków, Poland (5h50), then Budapest, Hungary (6h10), then 7h05 to Split",
        "Wrocław, Poland (5h15), then Vienna, Austria (5h30), then 7h35 to Split",
    ]
    one = await sleep_on_the_way(Halting(far, good), said("Autem"), brief, road)
    assert "about 6 and 12 hours" in one and "has checked one: Kraków" in one
    # The user does not want Hungary, and the note has it in Polish.
    lost = Halts(["Nowhere, Poland", "Graz, Austria"], [300, 300, 300])
    without = brief.model_copy(update={"rejected": [Rejected(place="Węgry")]})
    told = await sleep_on_the_way(Halting(good, lost, other), said("Autem"), without, road)
    assert "has checked one: Wrocław" in told and "Budapest" not in told
    # Without the source it says nothing about the towns, not that there are none.
    silent = await sleep_on_the_way(Halting(), said("Autem"), brief, road)
    assert "about 6 and 12 hours" in silent and "checked" not in silent


@pytest.mark.parametrize(("minutes", "refused"), [(1075, True), (590, False)])
async def test_a_long_drive_needs_a_night_on_the_way(minutes, refused):
    async def refusal(text: str, brief: TripBrief, road: RoadOffer | None) -> str | None:
        return await sleep_on_the_way(Halting(), said(text), brief, road)

    leg = RoadLeg(start="Gdańsk", end="Split", day=date(2027, 7, 10), km=1600, minutes=minutes)
    road = RoadOffer.model_construct(legs=[leg])
    brief = TripBrief(transport="car", destination="Split, Chorwacja")
    told = await refusal("Autem do Splitu", brief, road)
    assert bool(told) == refused
    assert not refused or (
        "17h55" in told and "about 6 and 12 hours of driving from Gdańsk" in told
    )
    assert await refusal("Autem do Splitu", brief, None) is None
    longer = await refusal("Autem", brief.model_copy(update={"nights": 10}), road)
    assert not refused or "the other 6 night(s) in Split" in longer
    # A camper needs a shorter day, but not at the cost of most of the trip.
    camper = brief.model_copy(update={"transport": "camper"})
    assert [
        nights_on_the_way(camper.model_copy(update={"nights": n}), 950) for n in (10, 7, 2)
    ] == [2, 1, None]
    # A loop has such a drive only once, so there is time for it.
    loop = brief.model_copy(update={"nights": 4})
    assert [nights_on_the_way(loop, 960, drives) for drives in (1, 2)] == [2, None]
    # Two nights on the way there and two back do not fit, so it is only a warning on the card.
    short = brief.model_copy(update={"nights": 4})
    assert await refusal("Autem do Splitu", short, road) is None
