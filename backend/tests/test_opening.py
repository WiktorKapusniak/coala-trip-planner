"""Opening hours of the places in a plan."""

import asyncio
from datetime import date, time

import httpx
from langchain_core.messages import AIMessage, ToolMessage

from app.agent.opening import is_open, is_season_unknown, open_hours, said, sights_of
from app.search.providers.sights import Sight, Sights
from tests.test_chat import CARDS, Script, call, day, talk  # noqa: F401

SATURDAY, MONDAY = date(2027, 5, 8), date(2027, 5, 10)
MUSEUM = Sight(hours="Mo off; Tu-Su 11:00-17:00", country="ES")


def test_hours_of_one_day():
    assert open_hours(MUSEUM, MONDAY) == []
    hours = open_hours(MUSEUM, SATURDAY)
    assert said(hours) == "otwarte 11:00–17:00"
    assert (is_open(hours, time(11)), is_open(hours, time(17))) == (True, False)
    assert said(open_hours(Sight(hours="24/7"), MONDAY)) == "otwarte całą dobę"
    assert open_hours(Sight(hours="ask at the door"), MONDAY) is None
    assert open_hours(Sight(), MONDAY) is None


def test_gap_in_the_year_is_not_called_closed():
    park = Sight(hours="Oct 27-Mar 28 09:30-17:30; Mar 29-Aug 27 09:30-19:30", country="ES")
    assert open_hours(park, date(2027, 9, 14)) == []
    assert is_season_unknown(park, date(2027, 9, 14))
    assert not is_season_unknown(MUSEUM, MONDAY)
    assert not is_season_unknown(Sight(hours="Apr-Aug 10:00-18:00; Sep-Mar off"), date(2027, 12, 1))


async def test_map_is_asked_once_and_may_fail():
    asked = []

    def reply(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.params["q"])
        if "Prado" in asked[-1]:
            return httpx.Response(500)
        tags = {"opening_hours": "24/7"}
        found = {"extratags": tags, "address": {"country_code": "es"}}
        return httpx.Response(200, json=[found] if "Park" in asked[-1] else [])

    async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
        sights = Sights(client, pause=0)
        places = [("Park", "Madryt"), ("Prado", "Madryt"), ("Nic", "Madryt"), ("Park", "Madryt")]
        found = await sights_of(places, sights.find)
        await sights.find("Park", "Madryt")
    assert found["Park", "Madryt"] == Sight(hours="24/7", country="ES")
    assert found["Prado", "Madryt"] == found["Nic", "Madryt"] == Sight()
    assert asked.count("Park, Madryt") == 1


async def test_slow_map_does_not_hold_the_plan(monkeypatch):
    async def slow(name: str, town: str) -> Sight:
        await asyncio.sleep(0 if name == "a" else 5)
        return MUSEUM

    monkeypatch.setattr("app.agent.opening.PATIENCE", 0.05)
    assert list(await sights_of([("a", "x"), ("b", "x")], slow)) == [("a", "x")]


async def test_closed_museum_is_moved_and_the_hours_are_shown(talk):  # noqa: F811
    def visit(place: str, hour: str = "12:00", **more) -> dict:
        return {"what": "Muzeum", "hour": hour, "place": place, "can_close": True, **more}

    walks = [day(n, {"what": "Spacer", "hour": "17:00", "place": f"Park {n}"}) for n in (13, 14)]
    whole = [day(11, visit("Zamek")), day(12, visit("Katedra", town="Girona")), *walks]
    closed = [day(8), day(9, visit("Zoo")), day(10, visit("Picasso")), *whole]
    moved = [day(8), day(9, visit("Picasso")), day(10, visit("Zoo")), *whole]
    choose = [call("choose_variant", kind="sensible", words="rozsądny")]
    model = Script(
        lines=[
            *CARDS,
            *choose,
            call("save_day_plan", days=closed),
            call("save_day_plan", days=moved),
            AIMessage("Gotowe"),
            call("save_day_plan", days=closed),
            call("save_day_plan", days=closed),
            AIMessage("Gotowe"),
        ]
    )
    chat = talk(model, max_steps=20, monthly_limit_per_user_usd=100, monthly_limit_usd=100)
    chat.engine.sights = {"Picasso": MUSEUM, "Zoo": Sight(hours="24/7")}
    await chat.say("hej")
    view = (await chat.say("wybieram rozsądny"))[-1]["view"]
    refused, saved = [m.text for m in model.seen[-1] if isinstance(m, ToolMessage)][-2:]
    assert "Closed then: Picasso on Monday 2027-05-10 at 12:00 (Mo off;" in refused
    assert "open 2027-05-08 11:00–17:00, 2027-05-09" in refused
    assert saved.startswith("Saved")
    [plan] = [e["plan"]["days"] for e in view["entries"] if e["role"] == "plan"]
    assert plan[1]["items"][0]["note"] == "Otwarte 11:00–17:00 według OpenStreetMap"
    assert "Katedra%2C+Girona" in plan[4]["items"][0]["map_url"].replace("%20", "+")
    # The map may be wrong, so the second time the plan is saved, with a warning.
    view = (await chat.say("chcę Picassa w poniedziałek"))[-1]["view"]
    plan = [e["plan"]["days"] for e in view["entries"] if e["role"] == "plan"][-1]
    assert "Zamknięte cały dzień" in plan[2]["items"][0]["note"]


async def test_plan_is_corrected_by_single_days(talk):  # noqa: F811
    def visit(place: str, **more) -> dict:
        return {"what": "Zwiedzanie", "hour": "12:00", "place": place, "can_close": True, **more}

    whole = [day(8), *(day(n, visit(f"Miejsce {n}")) for n in range(9, 15))]
    # A repeated place and a closed one are told at once.
    whole[1], whole[2], whole[3] = day(9, visit("Zoo")), day(10, visit("Picasso")), whole[3]
    whole[4] = day(12, visit("Zoo"))
    model = Script(
        lines=[
            *CARDS,
            call("choose_variant", kind="sensible", words="rozsądny"),
            call("save_day_plan", days=whole),
            call("save_day_plan", days=[day(10, visit("Prado")), day(12, visit("Port"))]),
            call("save_day_plan", days=[day(10, visit("Park"))]),
            AIMessage("Gotowe"),
            call("save_day_plan", days=[day(13, visit("Plaża"))]),
            AIMessage("Zmienione"),
        ]
    )
    chat = talk(model, max_steps=20, monthly_limit_per_user_usd=100, monthly_limit_usd=100)
    park = Sight(hours="Jun-Aug 10:00-18:00")
    chat.engine.sights = {"Picasso": MUSEUM, "Prado": MUSEUM, "Park": park}
    await chat.say("hej")
    view = (await chat.say("wybieram rozsądny"))[-1]["view"]
    answers = [m.text for m in model.seen[-1] if isinstance(m, ToolMessage)][-3:]
    assert "Repeated: Zoo on 2027-05-12, already on 2027-05-09" in answers[0]
    assert "Picasso on Monday" in answers[0]
    # Another closed place is refused as well, not only the first one.
    assert "Prado on Monday" in answers[1] and "Repeated" not in answers[1]
    assert answers[2].startswith("Saved") and "no hours of Park" in answers[2]

    def places(view: dict) -> list[str]:
        plan = [e["plan"]["days"] for e in view["entries"] if e["role"] == "plan"][-1]
        return [d["items"][0]["place"] for d in plan[1:-1]]

    kept = ["Zoo", "Park", "Miejsce 11", "Port", "Miejsce 13", "Miejsce 14"]
    assert places(view) == kept
    view = (await chat.say("trzynastego wolę plażę"))[-1]["view"]
    assert places(view) == [*kept[:4], "Plaża", kept[5]]
