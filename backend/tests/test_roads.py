"""A trip in their own car: the way from home and back, its cost, the cards and the plan."""

import asyncio
from datetime import datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from langchain_core.messages import AIMessage, ToolMessage

from app.agent.compare import cautions
from app.agent.explorer import explore
from app.agent.finder import Pair, find_offers
from app.agent.road import time_there
from app.agent.route_finder import find_route_offers
from app.agent.savings import find_savings
from app.agent.state import BriefChanges, Car, Stop, TripBrief, main_place, searched_part
from app.search.places import Place
from app.search.providers.base import ProviderError
from app.search.providers.openvan import OpenVan, Vignette, read_tolls
from app.search.rides import RideSearch
from app.search.roads import RoadSearch, cheapest_vignettes
from app.search.schemas import RideQuery, RoadLeg, RoadOffer, RoadQuery, StayResults
from app.search.towns import Halts
from tests.conftest import WARSAW, load
from tests.test_agent_parts import END, START, STAYS, FakeEngine, stay
from tests.test_chat import Script, call, talk  # noqa: F401
from tests.test_ideas import areas
from tests.test_pdf import links, read
from tests.test_rides import NoFlights

DAY = timedelta(days=1)
ANSWERS = load("openvan.json")
PLACES = {
    "Warszawa": WARSAW,
    "Wiedeń": Place("Vienna", "Austria", 48.21, 16.37),
    "Wenecja": Place("Venice", "Italy", 45.44, 12.34),
    "Gdańsk": Place("Gdansk", "Poland", 54.35, 18.65),
    "Oslo": Place("Oslo", "Norway", 59.91, 10.75),
}
# By the latitudes, as the question has them.
PAIRS = {
    ("48.210", "52.230"): "warsaw_vienna",
    ("45.440", "48.210"): "vienna_venice",
    ("54.350", "59.910"): "gdansk_oslo",
}
TRIP = TripBrief(
    transport="car",
    origins=["Warszawa"],
    destination="Wiedeń",
    departure_date=START,
    return_date=END,
    adults=2,
)
# Fuel for 2 x 671 km, and ten days of vignettes in Austria and in Czechia.
VIENNA = Decimal("553.98") + 4 * (Decimal("12.80") + Decimal("12.24"))


class Places:
    async def resolve(self, text: str) -> Place:
        return PLACES[text.split(",")[0]]


class FakeRates:
    async def in_pln(self, currency: str) -> Decimal:
        return Decimal(4)


class Site:
    """Answers as openvan.camp does and counts the questions."""

    def __init__(self, tolls: bool = True) -> None:
        self.asked, self.tolls = [], tolls

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert "coala" not in request.headers["user-agent"].lower()
        if request.method == "POST":
            ends, what = httpx.Response(200, content=request.content).json()["waypoints"], "cost"
        else:
            ends, what = request.url.params["waypoints"].split("|"), "tolls"
        self.asked.append((what, *ends))
        latitudes = tuple(end.split(",")[0] for end in ends)
        if latitudes not in PAIRS:
            what, latitudes = "back", latitudes[::-1]
        if latitudes not in PAIRS or (what != "cost" and not self.tolls):
            return httpx.Response(502, json={"error": "route"})
        return httpx.Response(200, json=ANSWERS[PAIRS[latitudes]][what])


def roads(site: Site | None = None) -> RoadSearch:
    client = httpx.AsyncClient(transport=httpx.MockTransport(site or Site()))
    return RoadSearch(Places(), OpenVan(client), FakeRates())


async def road(home: str, *stops: str, days: tuple[int, ...], **more) -> RoadOffer:
    query = RoadQuery(home=home, stops=stops, days=[START + n * DAY for n in days], **more)
    return await roads().search(query)


async def test_way_there_and_back_with_fuel_and_vignettes():
    site = Site()
    query = RoadQuery(home="Warszawa", stops=["Wiedeń"], days=[START, END])
    source = roads(site)
    found = await source.search(query)
    assert [(leg.start, leg.end, leg.day) for leg in found.legs] == [
        ("Warszawa", "Wiedeń", START),
        ("Wiedeń", "Warszawa", END),
    ]
    assert (found.km, found.minutes, found.litres) == (1342, 860, 87)
    # A week between the two drives, so ten days of a vignette are cheaper than two single days.
    assert {fee.name: fee.total_price for fee in found.fees} == {
        "Winieta, Austria, 10 dni": Decimal("51.20"),
        "Winieta, Czechy, 10 dni": Decimal("48.96"),
    }
    assert found.fees[0].url == "https://shop.asfinag.at/en/"
    assert found.total_price == VIENNA == found.fuel_price + found.fees_price
    assert (found.fees_missing, found.countries) == (False, ["Austria", "Czechy", "Polska"])
    # Both directions share an answer, and the same trip needs no new ones.
    await source.search(query)
    assert len(site.asked) == 2


async def test_towns_to_sleep_in_with_the_checked_drives(monkeypatch):
    asked = []

    class Drives:
        async def drive(self, start, end, fuel, consumption):
            asked.append((start.name, end.name))
            if "Berlin" in (start.name, end.name):
                raise ProviderError("OpenVan nie odpowiada")
            east = "Linz" in (start.name, end.name)
            return SimpleNamespace(minutes=len(asked), countries=["PL", "UA" if east else "CZ"])

    leg = RoadLeg(start="Gdańsk", end="Wenecja", day=START, km=1500, minutes=950)
    way = RoadOffer.model_construct(legs=[leg], fuel="petrol", consumption=7)
    rows = await RoadSearch(Places(), Drives(), FakeRates()).halts(way, leg, 2, 4)
    # Four rows of two towns. The silent one is left out, and so is a way through Ukraine.
    assert len(asked) <= 12 and len(rows) == 2
    assert all(len(row.minutes) == len(row.towns) + 1 for row in rows)

    # One that hangs does not hold back the others, and is no reason to say that there are none.
    monkeypatch.setattr("app.search.roads.HALTS_SECONDS", 0.05)

    class Silent:
        async def drive(self, *_):
            await asyncio.sleep(60)

    with pytest.raises(ProviderError):
        await RoadSearch(Places(), Silent(), FakeRates()).halts(way, leg, 2, 4)


async def test_one_vignette_for_a_night_on_the_way():
    found = await road("Warszawa", "Wiedeń", "Wenecja", "Wiedeń", days=(0, 1, 7, 8))
    names = [fee.name for fee in found.fees]
    assert names.count("Winieta, Austria, 10 dni") == 1
    # Paid by the kilometre, there and back, in one line although it comes in pieces.
    [motorways] = [fee for fee in found.fees if fee.name == "Autostrady, Włochy"]
    assert motorways.total_price == pytest.approx(Decimal("136.40"), abs=Decimal("0.5"))
    assert len(found.legs) == 4


def test_cheapest_set_of_vignettes():
    offers = [Vignette(days=d, price=p) for d, p in ((1, 9), (10, 12), (60, 32))]

    def lengths(*days: int) -> list[int]:
        return [v.days for v in cheapest_vignettes([START + n * DAY for n in days], offers)]

    assert lengths(0) == [1]
    assert lengths(0, 7) == [10]
    assert sorted(lengths(0, 1, 14)) == [1, 10]
    assert lengths(0, 1, 14, 15, 28, 29) == [60]


async def test_long_drive_goes_on_the_next_day():
    # 9 hours of driving end the day, and nobody knows in which country.
    found = await road("Gdańsk", "Oslo", days=(0, 7))
    assert found.legs[0].minutes > 540
    assert found.fees and found.total_price > found.fuel_price


def test_what_the_source_does_not_know_is_said():
    ferry = {"type": "object", "country": "GB", "amount_eur": 148, "meta": {"kind": "tunnel"}}
    answer = {"items": [], "route_countries": ["FR", "GB"], "partial": False}
    # Nobody drives to an island for nothing.
    assert read_tolls(answer).unchecked == ["GB"]
    assert not read_tolls(answer | {"items": [ferry]}).partial
    assert read_tolls(answer | {"route_countries": ["MT"]}).partial is False


async def test_russian_name_never_reaches_the_card():
    found = await road("Gdańsk", "Oslo", days=(0, 7))
    assert not any("а" <= letter <= "я" for fee in found.fees for letter in fee.name.lower())
    assert any(fee.name.startswith("Opłata, ") for fee in found.fees)


async def test_silent_tolls_leave_the_fuel():
    query = RoadQuery(home="Warszawa", stops=["Wiedeń"], days=[START, END])
    found = await roads(Site(tolls=False)).search(query)
    assert (found.total_price, found.fees, found.fees_missing) == (Decimal("553.98"), [], True)
    with pytest.raises(ProviderError):
        await road("Warszawa", "Oslo", days=(0, 7))


def test_note_about_a_car():
    note = TripBrief(origins=["Gdańsk"], adults=2)
    by_car = note.updated(BriefChanges(transport="car", car=Car(fuel="diesel")))
    assert (by_car.car_or_usual.litres, note.car_or_usual.litres) == (5.5, 6.5)
    assert "origins" in by_car.model_copy(update={"origins": []}).missing()
    # What the car burns changes the price of a trip by car and of no other.
    thirsty = {"car": Car(consumption=12)}
    assert searched_part(by_car) != searched_part(by_car.model_copy(update=thirsty))
    assert searched_part(note) == searched_part(note.model_copy(update=thirsty))


def with_roads(engine, site: Site | None = None):
    engine.road = roads(site).search
    return engine


async def test_every_variant_holds_the_same_way():
    engine = with_roads(FakeEngine([], STAYS))
    found = await find_offers(engine, TRIP, print)
    assert engine.flight_queries == []
    cheapest = found.suggestions["cheapest"]
    assert cheapest.total == cheapest.stay.total_price + VIENNA
    assert {pair.road.id for pair in found.suggestions.values()} == {found.road.id}
    assert found.road in found.pool

    silent = with_roads(FakeEngine([], STAYS))
    trip = TRIP.model_copy(update={"origins": ["Oslo"]})
    found = await find_offers(silent, trip, print)
    assert found.road is None and "Nie udało się policzyć kosztu drogi" in found.warnings[0]
    assert found.suggestions["cheapest"].total == found.suggestions["cheapest"].stay.total_price


class Towns(FakeEngine):
    """The same three hotels in every town, on any days."""

    async def stays(self, query, around=None):
        self.stay_queries.append(query)
        offers = [
            stay(price * query.nights, rating, stars, query.check_in, query.check_out)
            for price, rating, stars in ((100, 6.5, 2), (200, 8.2, 3), (400, 9.2, 4))
            if rating >= float(query.min_rating or 0) and stars >= (query.min_stars or 0)
        ]
        for offer in offers:
            offer.city = query.destination
        return StayResults(offers=offers, price_floor_confirmed=True, airbnb_url="https://a.pl")

    async def polish_name(self, city, country):
        return city


LOOP = [
    Stop(city="Wiedeń", nights=1),
    Stop(city="Wenecja", nights=5),
    Stop(city="Wiedeń", nights=1),
]


async def test_route_by_car_is_a_loop_from_home():
    trip = TRIP.model_copy(update={"route": LOOP})
    found = await find_route_offers(with_roads(Towns([], [])), trip, print)
    cheapest = found.suggestions["cheapest"]
    assert [ride.in_road for ride in cheapest.rides] == [True, True]
    assert [(r.start, r.end, r.day) for r in cheapest.rides] == [
        ("Wiedeń", "Wenecja", START + DAY),
        ("Wenecja", "Wiedeń", START + 6 * DAY),
    ]
    # The same poor hotel twice in Vienna is one warning.
    assert [text.split(":")[0] for text in cautions(cheapest)] == ["Wiedeń", "Wenecja"]
    assert cheapest.unpriced == [] and cheapest.total == 700 + cheapest.road.total_price


async def test_rough_ideas_count_the_way():
    trip = TRIP.model_copy(update={"destination": None})
    ideas, missing = await explore(
        with_roads(Towns([], [])), trip, areas("Wiedeń", "Oslo"), lambda _: None
    )
    [vienna] = ideas
    assert (vienna.road_km, vienna.road_minutes, vienna.road_price) == (671, 430, VIENNA)
    assert vienna.total_price == 1400 + VIENNA
    assert "no way by car" in missing["Oslo"]


async def test_savings_count_the_way_in_both_sums():
    trip = TRIP.model_copy(update={"budget": 1000})
    found = await find_savings(with_roads(Towns([], [])), trip, lambda _: None)
    assert found.total_price == 1400 + VIENNA
    [shorter] = [card for card in found.cards if card.kinds == ["shorter"]]
    assert shorter.saved == 400
    assert "airport" not in [*found.useless, *found.unknown]


async def test_ways_between_stops_take_their_time_from_the_same_source():
    client = httpx.AsyncClient(transport=httpx.MockTransport(Site()))
    search = RideSearch(Places(), NoFlights(), roads=OpenVan(client))
    query = RideQuery(start="Warszawa", end="Wiedeń", day=START, by_car=True)
    [car], silent = await search.search(query)
    assert (car.mode, car.minutes, car.price_known, car.provider) == ("car", 430, False, "openvan")
    assert "travelmode=driving" in car.url and silent == []


def plan_days(first: str = "16:00") -> list[dict]:
    def item(hour: str, place: str) -> dict:
        return {"hour": hour, "what": f"Zwiedzanie: {place}", "place": place}

    places = ["Prater", "Belweder", "Hofburg", "Karlskirche", "Naschmarkt", "Kahlenberg"]
    days = [[item(first, "Stephansdom")], *([item("10:00", p)] for p in places), []]
    return [
        {"day": str(START + n * DAY), "title": f"Dzień {n + 1}", "items": items}
        for n, items in enumerate(days)
    ]


async def test_from_the_note_to_the_plan(talk):  # noqa: F811
    note = {
        "transport": "car",
        "origins": ["Warszawa"],
        "destination": "Wiedeń",
        "departure_date": str(START),
        "return_date": str(END),
        "adults": 2,
        "budget": 3000,
    }
    model = Script(
        lines=[
            call("update_trip_brief", changes=note),
            call("search_offers"),
            call(
                "propose_trip",
                cheapest_why="Najtaniej",
                sensible={"stay": "S2", "why": "Dobra ocena"},
                comfortable=None,
            ),
            AIMessage("Porównaj"),
            AIMessage("Zapisane, chcesz plan?"),
            call("save_day_plan", days=plan_days("12:00")),
            call("save_day_plan", days=plan_days()),
            AIMessage("Gotowe"),
        ]
    )
    chat = talk(model, monthly_limit_per_user_usd=100, monthly_limit_usd=100)
    with_roads(chat.engine)
    view = (await chat.say("autem do Wiednia"))[-1]["view"]
    answers = [m.text for m in model.seen[-1] if isinstance(m, ToolMessage)]
    assert "Warszawa to Wiedeń, 671 km, 7h10 of driving" in answers[1]
    assert "Nobody said what the car burns" in answers[1] and "Flights" not in answers[1]
    assert "the way by car 654 PLN" in answers[2]
    [proposal] = [e["proposal"] for e in view["entries"] if e["role"] == "proposal"]
    for variant in proposal["variants"]:
        assert variant["flight"] is None and Decimal(variant["road"]["total_price"]) == VIENNA
        assert Decimal(variant["total_price"]) == Decimal(variant["stay"]["total_price"]) + VIENNA
    assert view["brief"]["transport"] == "car"

    view = (await chat.say("Wybieram najtańszy", choice="cheapest"))[-1]["view"]
    assert Decimal(view["chosen"]["total_price"]) == Decimal(proposal["variants"][0]["total_price"])
    # They leave at seven and rest a quarter of an hour after every two hours.
    assert "get there about 2027-05-08 15:15" in model.seen[-1][-1].text
    view = (await chat.say("tak"))[-1]["view"]
    assert "does not fit: they are free from 2027-05-08 15:15" in model.seen[-1][-3].text
    [plan] = [e["plan"] for e in view["entries"] if e["role"] == "plan"]
    there, back = plan["days"][0]["items"][0], plan["days"][-1]["items"][-1]
    assert (there["hour"], there["what"]) == ("07:00", "Samochodem: Warszawa – Wiedeń")
    assert "671 km, około 7 h 10 min jazdy" in there["note"] and "15:15" in there["note"]
    assert (back["hour"], back["what"]) == ("13:45", "Samochodem: Wiedeń – Warszawa")

    pdf = await chat.client.get(f"/api/conversations/{chat.id}/pdf")
    reader, text = read(pdf.content)
    text = text.replace("\xa0", " ")
    for words in ("Droga autem", "87 l, benzyna, 6,5 l na 100 km", "Winieta, Austria, 10 dni"):
        assert words in text
    assert {"https://openvan.camp/", "https://edalnice.gov.cz/"} <= links(reader)


async def test_car_in_the_profile_and_in_the_note_by_hand(talk):  # noqa: F811
    chat = talk(Script(lines=[]))
    usual = {"origins": ["Gdańsk"], "adults": 2, "car": {"fuel": "lpg", "consumption": 10}}
    saved = await chat.client.put("/api/profile", json={"usual": usual, "rejected": []})
    assert saved.status_code == 200, saved.text
    chat.id = (await chat.client.post("/api/conversations")).json()["id"]
    url = f"/api/conversations/{chat.id}/note"
    view = (await chat.client.patch(url, json={"transport": "car"})).json()
    assert view["brief"]["transport"] == "car"
    assert view["brief"]["car"] == {"fuel": "lpg", "consumption": 10}


def test_drive_longer_than_a_day():
    leg = {"start": "Gdańsk, Polska", "end": "Split, Chorwacja", "km": 1650, "minutes": 1030}
    back = leg | {"start": leg["end"], "end": leg["start"], "day": END}
    far = RoadOffer(
        provider="openvan",
        seller="OpenVan.camp",
        total_price=2000,
        currency="PLN",
        url="https://openvan.camp/",
        legs=[leg | {"day": START}, back],
        fuel="petrol",
        consumption=6.5,
        litres=214,
        fuel_price=2000,
    )
    assert time_there(far) == (
        datetime(START.year, START.month, START.day, 23, 59),
        datetime(END.year, END.month, END.day, 2, 30),
    )
    far_pair = Pair(None, STAYS[1], road=far)
    told = cautions(far_pair)
    assert told[0] == "Gdańsk – Split: 17 h jazdy, przyda się nocleg po drodze"
    assert len([t for t in told if "jazdy" in t]) == 1
    assert "koszt drogi dla jednego auta, a jedzie 6 osób" in cautions(far_pair, people=6)


async def test_route_with_too_long_a_drive_goes_back_for_a_night(talk, monkeypatch):  # noqa: F811
    """A family chose a card and only then read that its first day was nine hours at the wheel."""
    monkeypatch.setattr("app.agent.route_tools.TOO_LONG_DAY", 7 * 60)
    stops = [
        {"city": s.city, "country": c, "nights": s.nights, "see": "Starówka"}
        for s, c in zip(LOOP, ("Austria", "Włochy", "Austria"), strict=True)
    ]
    idea = [{"name": "Wenecja autem", "why": "Laguna", "stops": stops}]
    note = {"transport": "car", "origins": ["Warszawa"], "adults": 2}
    note |= {"departure_date": str(START), "return_date": str(START + 7 * DAY)}

    async def where(city):
        return PLACES[city]

    lines = [
        call("update_trip_brief", changes=note),
        call("propose_routes", routes=idea),
        call("propose_routes", routes=idea, long_drives=True),
        AIMessage("Wybierz"),
    ]
    model = Script(lines=lines)
    chat = talk(model, monthly_limit_per_user_usd=100, monthly_limit_usd=100)
    chat.service._engine = engine = with_roads(Towns([], []))
    engine.where = where

    async def halts(road, leg, nights, count):
        return [Halts(["Brno, Czechia"] * nights, [200, 100])]

    engine.halts = halts
    view = (await chat.say("autem do Wenecji"))[-1]["view"]
    told = [m.text for m in model.seen[-1] if m.type == "tool"]
    assert "NOT SHOWN Wenecja autem: Warszawa to Wiedeń" in told[1]
    assert "Add a night in a town on the way" in told[1]
    # Once, although the way back is too long as well.
    checked = "Checked towns for the drive from Warszawa: Brno, Czechia (3h20), then 1h40 to Wiedeń"
    assert checked in told[1] and told[1].count("Checked") == 1
    assert "One route is on the screen" in told[2]
    assert len([e for e in view["entries"] if e["role"] == "routes"]) == 1


def test_photo_is_of_the_longest_stop():
    assert main_place(TRIP.model_copy(update={"route": LOOP})) == "Wenecja"
    assert main_place(TRIP) == TRIP.destination
