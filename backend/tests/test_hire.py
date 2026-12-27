"""A car hired where they land: which one the code takes, the cards, the plan and the PDF."""

import json
from datetime import datetime, time
from decimal import Decimal
from itertools import pairwise

import httpx
import pytest
from langchain_core.messages import AIMessage, ToolMessage

from app.agent.compare import cautions
from app.agent.explorer import explore
from app.agent.finder import Pair, find_offers
from app.agent.hire import NO_CARS, NO_HIRE, hire_query
from app.agent.route_finder import find_route_offers
from app.agent.state import BriefChanges, searched_part
from app.search.providers.base import ProviderError
from app.search.providers.octotrip import OctoTrip
from app.search.schemas import HireOffer, HireQuery, RoadLeg, RoadOffer, RoadQuery
from tests.test_agent_parts import BRIEF, END, FLIGHTS, START, STAYS, FakeEngine, flight
from tests.test_chat import Script, call, talk  # noqa: F401
from tests.test_ideas import Explorer, areas
from tests.test_pdf import links, read
from tests.test_roads import DAY, Site, plan_days, roads
from tests.test_routes import RouteEngine
from tests.test_savings import CITY, TOUR, CityEngine, savings

RENTS = BRIEF.model_copy(update={"hired_car": "any"})
QUERY = HireQuery(
    pickup="CTA",
    dropoff="CTA",
    start=datetime.combine(START, time(11)),
    end=datetime.combine(END, time(7)),
)


def car(price: float, **more) -> dict:
    return {
        "name": f"Car  {price:.0f}",
        "vendor": "Hire Company",
        "category": "Economy",
        "sipp": "CDMR",
        "transmission": "manual",
        "passengers": 5,
        "mileage": "Unlimited",
        "price": price,
        "currency": "PLN",
        "booking_url": f"https://hire.example/{price:.0f}",
        "deposit": 3000.0,
        "excess": 4500.5,
        "free_cancellation": True,
    } | more


class Desk:
    """Answers as the MCP server does, with JSON in a text."""

    def __init__(self, *cars: dict, **more) -> None:
        place = "Catania Fontanarossa Airport"
        self.answer = {
            "pickup_location_resolved": place,
            "dropoff_location_resolved": place,
            "rental_days": 7,
            "results": list(cars),
        } | more
        self.asked: list[dict] = []

    async def __call__(self, tool: str, question: dict) -> dict:
        assert tool == "search"
        self.asked.append(question)
        return {"result": json.dumps(self.answer)}

    async def pick(self, **more) -> HireOffer | None:
        return await OctoTrip(self).search(QUERY.model_copy(update=more))


async def test_cheapest_car_and_other_classes():
    desk = Desk(
        car(700),
        car(500, mileage="350 Km"),
        car(620),
        car(900, category="SUV"),
        car(1100, category="SUV"),
        car(400, currency="EUR"),
    )
    source = OctoTrip(desk)
    found = await source.search(QUERY)
    # The cheapest one has too few kilometres for a week of trips.
    assert (found.name, found.total_price, found.days) == ("Car 620", Decimal("620.00"), 7)
    assert (found.km_limit, found.km_known, found.excess) == (None, True, Decimal("4500.50"))
    assert [(o.category, o.total_price) for o in found.others] == [("SUV", 900)]
    # The code of an airport means a town elsewhere to this source, so it gets the name.
    assert "Catania" in desk.asked[0]["location"] and "dropoff_location" not in desk.asked[0]
    assert (desk.asked[0]["pickup_time"], desk.asked[0]["dropoff_time"]) == ("11:00", "07:00")
    await source.search(QUERY.model_copy(update={"people": 5}))
    assert len(desk.asked) == 1


async def test_car_that_suits_them():
    small, electric = car(300, sipp="MDMR"), car(350, sipp="CDAE", transmission="automatic")
    desk = Desk(
        small, electric, car(600), car(800, transmission="automatic"), car(950, passengers=9)
    )
    assert (await desk.pick()).total_price == 300
    assert (await desk.pick(people=4)).total_price == 600
    assert (await desk.pick(people=7)).total_price == 950
    assert (await desk.pick(automatic=True)).total_price == 800
    assert await desk.pick(people=12) is None
    # An electric one is better than none, and a limit is said when there is nothing without it.
    only = await Desk(electric | {"mileage": "350 Km"}).pick()
    assert (only.electric, only.km_limit) == (True, 350)
    assert (await Desk(car(300, mileage="0 None")).pick()).km_known is False


async def test_no_price_from_a_wrong_place_or_from_an_error():
    assert await Desk(car(300), pickup_location_resolved="Catania Street, Chicago").pick() is None
    assert await Desk(error="no_results").pick() is None
    with pytest.raises(ProviderError):
        await Desk(error="rate_limited").pick()
    with pytest.raises(ProviderError):
        await Desk(car(300)).pick(pickup="XXX")


class Cars:
    """A car for any hours. It costs more when it is given back elsewhere."""

    def __init__(self, engine: FakeEngine, price: int | None = 700, **more) -> None:
        self.asked, self.price, self.more = [], price, more
        engine.hire = self.hire

    async def hire(self, query: HireQuery) -> HireOffer | None:
        self.asked.append(query)
        if self.price is None:
            return None
        return HireOffer(
            provider="octotrip",
            seller="Hire Company",
            total_price=self.price + 900 * (query.pickup != query.dropoff),
            currency="PLN",
            url="https://hire.example/1",
            name="Fiat Panda",
            category="Economy",
            automatic=query.automatic,
            seats=4,
            pickup=query.pickup,
            dropoff=query.dropoff,
            pickup_place="Barcelona Airport",
            dropoff_place="Barcelona Airport",
            start=query.start,
            end=query.end,
            days=7,
            deposit=6000,
            **self.more,
        )


class Silent(Cars):
    async def hire(self, query: HireQuery) -> HireOffer | None:
        raise ProviderError("OctoTrip nie odpowiada")


def test_hours_between_the_flights():
    query = hire_query(flight(600), RENTS)
    # It lands at ten, and the flight home leaves at nine a week later.
    assert (query.start, query.end) == (QUERY.start, QUERY.end)
    assert (query.pickup, query.dropoff, query.people) == ("BCN", "BCN", 2)
    assert hire_query(flight(600, end=START), RENTS) is None


async def test_every_variant_holds_a_car_for_its_flight():
    engine = FakeEngine(FLIGHTS, STAYS)
    cars = Cars(engine)
    found = await find_offers(engine, RENTS, print)
    assert found.suggestions["cheapest"].total == 1400 + 700
    for pair in found.suggestions.values():
        assert (pair.hire.start, pair.hire.end) == (
            hire_query(pair.flight, RENTS).start,
            hire_query(pair.flight, RENTS).end,
        )
        assert pair.hire in found.pool
    # Flights at the same hours share a question.
    assert len(cars.asked) == 2
    assert not [w for w in found.warnings if "wynajm" in w]


@pytest.mark.parametrize(("cars", "warning"), [(Silent, NO_HIRE), (Cars, NO_CARS)])
async def test_without_a_price_the_trip_stays_and_says_so(cars, warning):
    engine = FakeEngine(FLIGHTS, STAYS)
    cars(engine, None)
    found = await find_offers(engine, RENTS, print)
    assert found.suggestions["cheapest"].total == 1400
    assert warning in found.warnings and found.hires == []


async def test_nobody_asks_for_a_car_they_do_not_want():
    engine = FakeEngine(FLIGHTS, STAYS)
    cars = Cars(engine)
    await find_offers(engine, BRIEF, print)
    assert cars.asked == []
    by_car = BRIEF.updated(BriefChanges(transport="car"))
    assert searched_part(by_car) == searched_part(by_car.model_copy(update={"hired_car": "any"}))
    assert searched_part(BRIEF) != searched_part(RENTS)


async def test_what_to_know_about_the_car():
    engine = FakeEngine([], [])
    late = QUERY.model_copy(update={"start": datetime.combine(START, time(23))})
    told = cautions(
        Pair(flight(600), STAYS[1], hire=await Cars(engine, electric=True, km_limit=900).hire(late))
    )
    assert "kaucja za auto 6000 zł na karcie kredytowej" in told
    assert "auto elektryczne, koszt ładowania poza sumą" in told
    assert "odbiór auta o 23:00, sprawdź godziny wypożyczalni" in told
    assert "auto z limitem 900 km" in told


async def test_road_between_the_stops_without_the_way_from_home():
    site = Site()
    query = RoadQuery(stops=["Wiedeń", "Wenecja"], days=[START + 3 * DAY])
    found = await roads(site).search(query)
    assert found.from_home is False
    assert [(leg.start, leg.end) for leg in found.legs] == [("Wiedeń", "Wenecja")]


async def road_between(query: RoadQuery) -> RoadOffer:
    legs = [
        RoadLeg(start=start, end=end, day=day, km=300, minutes=240)
        for (start, end), day in zip(pairwise(query.stops), query.days, strict=True)
    ]
    return RoadOffer(
        provider="openvan",
        seller="OpenVan.camp",
        total_price=300,
        currency="PLN",
        url="https://openvan.camp/",
        legs=legs,
        from_home=query.home is not None,
        fuel="petrol",
        consumption=6.5,
        litres=39,
        fuel_price=300,
    )


async def test_route_in_a_hired_car():
    engine = RouteEngine()
    engine.road = road_between
    cars = Cars(engine)
    trip = TOUR.model_copy(update={"hired_car": "any"})
    found = await find_route_offers(engine, trip, print)
    cheapest = found.suggestions["cheapest"]
    assert [ride.in_road for ride in cheapest.rides] == [True, True]
    assert cheapest.road.from_home is False and cheapest.unpriced == []
    parts = cheapest.flight, cheapest.hire, cheapest.road, *cheapest.stays
    assert cheapest.total == sum(part.total_price for part in parts)
    # Given back in the town they fly home from, with kilometres for trips around the stops.
    query = cars.asked[0]
    assert (query.pickup, query.dropoff) == ("CPH", "BGO") and cheapest.hire.total_price == 1600
    assert query.km == 600 + 50 * ((query.end - query.start).days + 1)


async def test_ideas_and_savings_count_the_car():
    engine = Explorer(FLIGHTS, STAYS)
    Cars(engine)
    trip = RENTS.model_copy(update={"destination": None})
    ideas, _ = await explore(engine, trip, areas("Crete"), lambda _: None)
    [chania] = ideas
    assert (chania.hire_price, chania.hire_missing) == (700, False)
    assert chania.total_price == chania.flight_price + chania.stay_price + 700

    week = CityEngine()
    Cars(week)
    without = await savings(week, CITY)
    with_car = await savings(week, CITY.model_copy(update={"hired_car": "any"}))
    assert with_car.total_price == without.total_price + 700


async def test_from_the_note_to_the_plan(talk):  # noqa: F811
    note = {
        "origins": ["Warszawa"],
        "destination": "Barcelona",
        "departure_date": str(START),
        "return_date": str(END),
        "adults": 2,
        "hired_car": "any",
    }
    model = Script(
        lines=[
            call("update_trip_brief", changes=note),
            call("search_offers"),
            call("propose_trip", cheapest_why="Najtaniej", sensible=None, comfortable=None),
            AIMessage("Porównaj"),
            AIMessage("Zapisane, chcesz plan?"),
            call("save_day_plan", days=plan_days("12:00")),
            AIMessage("Gotowe"),
        ]
    )
    chat = talk(model, monthly_limit_per_user_usd=100, monthly_limit_usd=100)
    Cars(chat.engine)
    view = (await chat.say("lot i auto na miejscu"))[-1]["view"]
    answers = [m.text for m in model.seen[-1] if isinstance(m, ToolMessage)]
    assert "== A hired car, already in the sum" in answers[1]
    assert "hired car 700 PLN for 7 days: Fiat Panda or similar" in answers[1]
    assert view["brief"]["hired_car"] == "any"
    [proposal] = [e["proposal"] for e in view["entries"] if e["role"] == "proposal"]
    [variant] = proposal["variants"][:1]
    assert (variant["hire"]["name"], Decimal(variant["total_price"])) == ("Fiat Panda", 2100)

    await chat.say("Wybieram najtańszy", choice="cheapest")
    view = (await chat.say("tak"))[-1]["view"]
    [plan] = [e["plan"] for e in view["entries"] if e["role"] == "plan"]
    first, last = plan["days"][0]["items"], plan["days"][-1]["items"]
    assert [i for i in first if i["what"] == "Odbiór auta, lotnisko BCN"]
    assert [i for i in last if i["what"] == "Zwrot auta, lotnisko BCN"]

    pdf = await chat.client.get(f"/api/conversations/{chat.id}/pdf")
    reader, text = read(pdf.content)
    text = text.replace("\xa0", " ")
    for words in ("Wynajęte auto", "Fiat Panda lub podobne", "Auto na 7 dni"):
        assert words in text
    assert "https://hire.example/1" in links(reader)


async def test_card_says_that_the_price_of_the_car_is_missing(talk):  # noqa: F811
    note = {
        "origins": ["Warszawa"],
        "destination": "Barcelona",
        "departure_date": str(START),
        "return_date": str(END),
        "adults": 2,
        "hired_car": "any",
    }
    model = Script(
        lines=[
            call("update_trip_brief", changes=note),
            call("search_offers"),
            call("propose_trip", cheapest_why="Najtaniej", sensible=None, comfortable=None),
            AIMessage("Porównaj"),
            AIMessage("Zapisane"),
        ]
    )
    chat = talk(model, monthly_limit_per_user_usd=100, monthly_limit_usd=100)
    Silent(chat.engine)
    view = (await chat.say("lot i auto na miejscu"))[-1]["view"]
    [proposal] = [e["proposal"] for e in view["entries"] if e["role"] == "proposal"]
    assert proposal["variants"][0]["cautions"][0] == "suma bez ceny wynajmu auta"
    await chat.say("Wybieram najtańszy", choice="cheapest")
    pdf = await chat.client.get(f"/api/conversations/{chat.id}/pdf")
    _, text = read(pdf.content)
    assert "Nie obejmują wynajmu auta, paliwa" in " ".join(text.split())


async def test_car_in_the_note_by_hand(talk):  # noqa: F811
    chat = talk(Script(lines=[]))
    chat.id = (await chat.client.post("/api/conversations")).json()["id"]
    url = f"/api/conversations/{chat.id}/note"
    view = (await chat.client.patch(url, json={"hired_car": "automatic"})).json()
    assert view["brief"]["hired_car"] == "automatic"
    refused = await chat.client.patch(url, json={"hired_car": "truck"})
    assert refused.status_code == httpx.codes.UNPROCESSABLE_ENTITY
