"""A trip through several places: the note, the choice of rides, the search and a whole talk."""

from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from app.agent import route_tools
from app.agent.finder import Pair
from app.agent.period import Period
from app.agent.plan_tools import PlanDay
from app.agent.route import nights_of, pick_rides, shorter_order, usable_rides
from app.agent.route_finder import find_route_offers, route_flights
from app.agent.route_plan import with_towns
from app.agent.route_tools import RouteIdea, RouteStop, _best_way, _in_order, _wanted_ends
from app.agent.state import BriefChanges, Rejected, Stop, TripBrief
from app.agent.tools import describe_route
from app.search.providers.base import PlaceError, ProviderError
from app.search.schemas import (
    FlightOffer,
    FlightResults,
    RideOffer,
    Segment,
    StayOffer,
    StayResults,
)
from tests.test_chat import Script, call, talk  # noqa: F401
from tests.test_pdf import read

DAY = timedelta(days=1)
START = date(2027, 5, 8)
CPH, OSL, BGO = "Kopenhaga, Dania", "Oslo, Norwegia", "Bergen, Norwegia"
AIRPORTS = {"Warszawa": "WAW", "Gdańsk": "GDN", CPH: "CPH", OSL: "OSL", BGO: "BGO"}
WHERE = {CPH: (55.68, 12.57), OSL: (59.91, 10.75), BGO: (60.39, 5.32)}
ROUTE = [
    Stop(city=CPH, nights=2),
    Stop(city=OSL, nights=2),
    Stop(city=BGO, nights=3, by="train"),
]
BRIEF = TripBrief(
    origins=["Warszawa"],
    destination=CPH,
    route=ROUTE,
    departure_date=START,
    return_date=START + 7 * DAY,
    adults=2,
    budget=9000,
)


def ride(
    mode: str, start: str, end: str, day: date, minutes: int, price: int | None, hour: int = 9
) -> RideOffer:
    leaves = datetime(day.year, day.month, day.day, hour) if price is not None else None
    return RideOffer(
        provider="test",
        seller=f"{mode} company",
        total_price=price or 0,
        price_known=price is not None,
        currency="PLN",
        url="https://ride.example/x",
        mode=mode,
        start=start,
        end=end,
        day=day,
        minutes=minutes,
        km=300,
        people=2,
        departure=leaves,
        arrival=leaves and leaves + timedelta(minutes=minutes),
    )


class RouteEngine:
    """Knows three towns. Flights cost more on every day but the tenth of May."""

    def __init__(self) -> None:
        self.flight_queries, self.stay_queries = [], []
        self.closed: set[str] = set()
        self.calendar: dict[date, float] = {}
        self.kiwi_is_silent = False
        self.google_questions = 0

    async def check_place(self, text):
        return text

    async def polish_name(self, city, country):
        return {"Copenhagen": CPH, "Oslo": OSL, "Bergen": BGO}[city]

    async def where(self, text):
        return WHERE[text]

    async def cheapest_days(self, query, homes, home, first, last):
        return {d: price for d, price in self.calendar.items() if first <= d <= last}

    async def google_ways(self, there, back, homes):
        self.google_questions += 1
        found = {}
        for home in homes:
            ways = there.model_copy(update={"origins": [home]}), back
            offers = [await self._fly(way, "google_flights") for way in ways]
            found[home] = tuple(offers)
        return found, []

    async def flights(self, query, compare=True, google=True):
        self.flight_queries.append(query)
        if self.kiwi_is_silent:
            raise ProviderError("Kiwi chwilowo nie odpowiada")
        return FlightResults(offers=await self._fly(query, "kiwi"))

    async def _fly(self, query, provider):
        a, b = AIRPORTS[query.origins[0]], AIRPORTS[query.destination]
        days = [
            query.departure_date + timedelta(days=n)
            for n in range(-query.flex_days, query.flex_days + 1)
        ]
        dear = {"BGO": 300}.get(a, 200) + 200 * (b == "BGO")
        offers = []
        for day in filter(lambda d: query.allows(d, None), days):
            price = dear - 100 * (day in (date(2027, 5, 10), date(2027, 5, 17)))
            leaves = datetime(day.year, day.month, day.day, 10)
            segment = Segment(
                carrier="LOT",
                flight_number=f"LO{a}{b}",
                from_airport=a,
                to_airport=b,
                departure=leaves,
                arrival=leaves + timedelta(hours=2),
            )
            offers.append(
                FlightOffer(
                    provider=provider,
                    seller=provider,
                    total_price=price,
                    currency="PLN",
                    url="https://kiwi.com/x",
                    outbound=[segment],
                )
            )
        return offers

    async def rides(self, query, quick=False):
        way = query.start, query.end, query.day
        if query.start == CPH:
            ferry = ride("ferry", *way, 17 * 60, 300, hour=16)
            trains = [ride("train", *way, 420, None)]
            return [ferry, ride("plane", *way, 250, 700), *trains], []
        found = [
            ride("plane", *way, 235, 600),
            ride("train", *way, 395, None),
            ride("car", *way, 416, None),
        ]
        return found, ["Nie udało się sprawdzić autobusów: Oslo – Bergen"]

    async def stays(self, query, around=None):
        self.stay_queries.append(query)
        offers = (
            []
            if query.destination in self.closed
            else [
                StayOffer(
                    provider="trivago",
                    seller="Booking.com",
                    total_price=price * query.nights,
                    currency="PLN",
                    url="https://trivago.com/x",
                    name=f"{query.destination.split(',')[0]} {rating}",
                    city=query.destination,
                    check_in=query.check_in,
                    check_out=query.check_out,
                    rating=rating,
                    reviews=500,
                    stars=stars,
                )
                for price, rating, stars in ((150, 6.5, 2), (250, 8.2, 3), (400, 9.2, 4))
                if rating >= float(query.min_rating or 0) and stars >= (query.min_stars or 0)
            ]
        )
        return StayResults(offers=offers, price_floor_confirmed=True, airbnb_url="https://a.pl")


def note(**changes) -> TripBrief:
    return TripBrief(origins=["Warszawa"], adults=2).updated(BriefChanges(**changes))


def test_route_sets_the_destination_and_the_length_of_the_trip():
    brief = note(route=ROUTE, departure_date=START)
    assert (brief.destination, brief.return_date) == (CPH, START + 7 * DAY)
    assert brief.missing() == []
    longer = brief.updated(BriefChanges(return_date=START + 9 * DAY))
    assert [s.nights for s in longer.route] == [3, 3, 3]
    shorter = brief.updated(BriefChanges(nights=4))
    assert sum(s.nights for s in shorter.route) == 4
    with pytest.raises(ValueError, match="3 stops need at least 3 nights"):
        brief.updated(BriefChanges(nights=2))


def test_loose_time_takes_its_length_from_the_route():
    may = {"when": {"first_day": "2027-05-01", "last_day": "2027-05-31"}}
    brief = note(route=ROUTE, **may)
    assert (brief.nights, brief.return_date - brief.departure_date) == (7, 7 * DAY)
    more = [*ROUTE[:2], Stop(city=BGO, nights=5)]
    assert brief.updated(BriefChanges(route=more)).nights == 9


def test_one_place_ends_the_route():
    brief = note(route=ROUTE, departure_date=START)
    assert brief.updated(BriefChanges(destination="Rzym")).route == []
    one = brief.updated(BriefChanges(route=[Stop(city=OSL, nights=7)]))
    assert (one.destination, one.route) == (OSL, [])
    without = brief.updated(BriefChanges(reject=[Rejected(place="Oslo")]))
    assert (without.destination, without.route) == (None, [])


def test_rides_are_chosen_by_money_time_and_wishes():
    way = CPH, OSL, START + 2 * DAY
    slow, quick = ride("bus", *way, 500, 100), ride("plane", *way, 240, 700)
    ferry = ride("ferry", *way, 17 * 60, 300, hour=16)
    brief = BRIEF.model_copy(update={"route": ROUTE[:2]})
    assert pick_rides("cheapest", [[slow, quick]], brief) == [slow]
    assert pick_rides("comfortable", [[slow, quick]], brief) == [quick]
    # A night on a ferry is not seventeen hours lost.
    assert pick_rides("sensible", [[ferry, slow, quick]], brief) == [ferry]
    one_night = brief.model_copy(update={"route": [ROUTE[0], Stop(city=OSL, nights=1)]})
    assert pick_rides("sensible", [[ferry, quick]], one_night) == [quick]
    no_planes = brief.model_copy(update={"ride_modes": ["bus", "train"]})
    assert usable_rides([slow, quick, ferry], ROUTE[1], no_planes) == [slow]
    # Nobody goes by train there, and a route with a gap would be worse.
    only_trains = brief.model_copy(update={"ride_modes": ["train"]})
    assert usable_rides([slow, quick], ROUTE[1], only_trains) == [slow, quick]


def test_night_on_the_way_shortens_the_next_stay():
    ferry = ride("ferry", CPH, OSL, START + 2 * DAY, 17 * 60, 300, hour=16)
    train = ride("train", OSL, BGO, START + 4 * DAY, 395, None)
    first, second, third = nights_of(ROUTE, START, START, [ferry, train])
    assert first == (START, START + 2 * DAY)
    assert second == (START + 3 * DAY, START + 4 * DAY)
    assert third == (START + 4 * DAY, START + 7 * DAY)
    assert nights_of(ROUTE, START, START + 2 * DAY, [ferry, train]) is None


def test_going_back_and_forth_is_noticed():
    assert shorter_order([WHERE[CPH], WHERE[OSL], WHERE[BGO]]) is None
    order, saved = shorter_order([WHERE[CPH], WHERE[BGO], WHERE[OSL]])
    assert order in ([0, 2, 1], [1, 2, 0]) and saved > 100
    # Where they land and fly home from stays, when the order of the middle is enough.
    points = [(41.0, x) for x in (2.0, 8.0, 5.0, 12.0)]
    assert shorter_order(points)[0] == [0, 2, 1, 3]


def test_loop_by_car_ends_close_to_home():
    """Without the home the shortest way ended in Rovinj, 15 hours from Gdańsk, and good routes of
    the model never reached the screen."""
    gdansk = (54.35, 18.65)
    bratislava, rovinj, salzburg, brno = (48.15, 17.11), (45.08, 13.64), (47.8, 13.05), (49.2, 16.6)
    loop = [bratislava, rovinj, salzburg, brno]
    order, _ = shorter_order(loop)
    assert 1 in (order[0], order[-1])
    assert shorter_order(loop, gdansk) is None
    order, _ = shorter_order([rovinj, bratislava, brno, salzburg], gdansk)
    assert 0 in order[1:-1]


def test_only_the_end_named_by_the_user_is_kept():
    oslo, bergen, stockholm, copenhagen = WHERE[OSL], WHERE[BGO], (59.33, 18.07), WHERE[CPH]
    zigzag = [oslo, bergen, stockholm, copenhagen]
    assert shorter_order(zigzag, last=3)[0] == [1, 0, 2, 3]
    # A named town moves to its end, and the others find their place.
    venice, barcelona, nice = (45.44, 12.33), (41.39, 2.17), (43.7, 7.27)
    assert shorter_order([venice, barcelona, nice], first=0, last=1)[0] == [0, 2, 1]
    assert shorter_order([barcelona, venice], last=0)[0] == [1, 0]
    assert shorter_order([venice, barcelona], first=0, last=1) is None


async def test_cheaper_direction_is_offered_and_not_taken():
    route = [stop.model_copy(update={"by": None}) for stop in ROUTE]
    trip = BRIEF.model_copy(update={"route": route[::-1], "destination": BGO})
    _, same, [hint] = await _best_way(RouteEngine(), trip)
    assert same.route == route[::-1] and f"from {CPH} to {BGO}" in hint
    _, same, hints = await _best_way(RouteEngine(), trip, asked=True)
    assert same.route == route[::-1] and hints == []
    # The way they wrote is the cheaper one already.
    _, same, hints = await _best_way(RouteEngine(), trip.model_copy(update={"route": route}))
    assert same.route == route and hints == []


@pytest.mark.parametrize(("silent", "told"), [(True, "NOT be checked"), (False, "no flights")])
async def test_silent_source_is_not_called_a_lack_of_flights(monkeypatch, silent, told):
    route = [stop.model_copy(update={"by": None}) for stop in ROUTE]

    async def flights(engine, way, **_):
        if way.route[0].city != CPH:
            return await route_flights(engine, way, compare=False)
        if silent:
            raise ProviderError("Kiwi chwilowo nie odpowiada")
        return [], START, []

    monkeypatch.setattr(route_tools, "route_flights", flights)
    trip = BRIEF.model_copy(update={"route": route})
    found, way, [note] = await route_tools._best_way(RouteEngine(), trip)
    assert found and way.route == route[::-1] and told in note


def test_ends_are_found_in_both_languages():
    idea = RouteIdea.model_validate(IDEAS[0])
    stops = [RouteStop(city=city, nights=2, see="x") for city in (CPH, OSL, BGO)]
    assert _wanted_ends(idea, stops, ("Copenhagen", None)) == (0, None, [])
    assert _wanted_ends(idea, stops, (None, CPH)) == (None, 0, [])
    first, last, [note] = _wanted_ends(idea, stops, (None, "Madrid"))
    assert (first, last) == (None, None) and "Madrid is no stop" in note
    with pytest.raises(ValueError, match="both ends"):
        _wanted_ends(idea, stops, ("Oslo", "Oslo"))


async def test_the_end_named_by_the_user_reaches_the_card(talk):  # noqa: F811
    first = {"origins": ["Warszawa"], "adults": 2}
    dates = {"departure_date": str(START), "return_date": str(START + 7 * DAY)}
    model = Script(
        lines=[
            call("update_trip_brief", changes=first | dates),
            call("propose_routes", routes=IDEAS[:1], starts_in="Warsaw", ends_in="Copenhagen"),
            AIMessage("Pasuje?"),
        ]
    )
    chat = talk(model, monthly_limit_per_user_usd=100, monthly_limit_usd=100)
    chat.service._engine = RouteEngine()
    view = (await chat.say("objazdówka po Skandynawii, powrót z Kopenhagi"))[-1]["view"]
    [shown] = [entry["routes"] for entry in view["entries"] if entry["role"] == "routes"]
    assert [stop["city"] for stop in shown["cards"][0]["stops"]] == [BGO, OSL, CPH]
    told = model.seen[2][-1].text
    assert "One route is on the screen" in told and "Warsaw is no stop" in told


async def test_stops_are_put_in_order_instead_of_refused():
    stops = [
        RouteStop(city=CPH, nights=2, see="Nyhavn"),
        RouteStop(city=BGO, nights=3, see="Fløyen"),
        RouteStop(city=OSL, nights=1, see="Opera", by="train"),
    ]
    ordered, [note] = await _in_order(RouteEngine(), stops)
    if ordered[0].city != CPH:
        ordered = ordered[::-1]
    assert [(s.city, s.nights) for s in ordered] == [(CPH, 2), (OSL, 1), (BGO, 3)]
    # The train was between Bergen and Oslo, whichever way they go.
    assert {s.by for s in ordered} == {"train", None}
    assert "km shorter" in note
    fine = [stops[0], stops[2], stops[1]]
    assert await _in_order(RouteEngine(), fine) == (fine, [])


async def test_night_flight_is_told_with_the_offers():
    found = await find_route_offers(RouteEngine(), BRIEF, print)
    numbers = {
        str(o.id): f"{o.kind}{n}"
        for n, o in enumerate([*found.flights, *found.stays, *found.rides], 1)
    }
    assert "landing on a later day" not in describe_route(found, numbers, BRIEF)
    late = found.flights[0]
    late.outbound[-1].arrival += DAY
    text = describe_route(found, numbers, BRIEF)
    assert f"fewer than 2 nights are left in {CPH}" in text


async def test_whole_route_is_found_and_priced():
    engine = RouteEngine()
    found = await find_route_offers(engine, BRIEF, print)
    cheapest = found.suggestions["cheapest"]
    assert cheapest.flight.outbound[-1].to_airport == "CPH"
    assert cheapest.flight.inbound[0].from_airport == "BGO"
    assert [s.city for s in cheapest.stays] == [CPH, OSL, BGO]
    assert [r.mode for r in cheapest.rides] == ["ferry", "train"]
    # 200 there, 300 home, the ferry, and 2 + 1 + 3 nights, because one is on the ferry.
    assert cheapest.total == 200 + 300 + 300 + 6 * 150
    assert [r.mode for r in cheapest.unpriced] == ["train"]
    assert cheapest.likely_total > cheapest.total
    assert all(s.rating > 8 for s in found.suggestions["sensible"].stays)
    assert all(s.stars == 4 for s in found.suggestions["comfortable"].stays)
    assert {q.origins[0] for q in engine.flight_queries} == {"Warszawa", BGO}


async def test_cheapest_days_are_found_for_both_flights_at_once():
    may = {"when": {"first_day": "2027-05-01", "last_day": "2027-05-31"}}
    flights, start, _ = await route_flights(RouteEngine(), note(route=ROUTE, **may))
    assert start == date(2027, 5, 10)
    assert {f.total_price for f in flights} == {300}


async def test_calendar_chooses_the_day_when_kiwi_is_silent():
    engine = RouteEngine()
    engine.kiwi_is_silent = True
    engine.calendar = {START + n * DAY: 100 - n for n in range(20)}
    brief = BRIEF.model_copy(update={"flex_days": 5})
    flights, start, _ = await route_flights(engine, brief, compare=False)
    # Later is cheaper here, and the last day that may be chosen is five days after the note.
    assert start == START + 5 * DAY
    assert {f.provider for f in flights} == {"google_flights"}


async def test_rough_price_keeps_to_the_days_of_a_weekend():
    engine = RouteEngine()
    # The cheapest day is Monday the tenth, but a weekend starts on Thursday or Friday.
    period = Period(first=date(2027, 5, 9), last=date(2027, 5, 16), weekend=True)
    route = [Stop(city=CPH, nights=1), Stop(city=OSL, nights=2)]
    brief = BRIEF.model_copy(
        update={
            "route": route,
            "period": period,
            "flex_days": 10,
            "return_date": START + 3 * DAY,
        }
    )
    _, start, _ = await route_flights(engine, brief, compare=False)
    assert start == date(2027, 5, 13)


async def test_rough_price_takes_few_questions():
    engine = RouteEngine()
    _, start, _ = await route_flights(
        engine, BRIEF.model_copy(update={"flex_days": 5}), compare=False
    )
    assert start == date(2027, 5, 10)
    # Both ways for the whole time, and then both ways on the best day.
    assert [q.flex_days for q in engine.flight_queries] == [5, 5, 0, 0]


async def test_google_answers_for_silent_kiwi():
    engine = RouteEngine()
    engine.kiwi_is_silent = True
    flights, _, warnings = await route_flights(engine, BRIEF, compare=False)
    assert {f.provider for f in flights} == {"google_flights"}
    assert "Kiwi chwilowo nie odpowiada" in warnings
    with pytest.raises(ProviderError, match="Kiwi chwilowo nie odpowiada"):
        await route_flights(engine, BRIEF, compare=False, rescue=False)


async def test_route_compares_with_google_once():
    engine = RouteEngine()
    flights, _, _ = await route_flights(engine, BRIEF)
    assert engine.google_questions == 1
    assert [p.provider for p in flights[0].other_prices] == ["google_flights"]


async def test_town_without_beds_is_named():
    engine = RouteEngine()
    engine.closed = {OSL}
    found = await find_route_offers(engine, BRIEF, print)
    assert found.suggestions == {}
    assert f"Brak noclegów: {OSL}" in found.warnings


IDEAS = [
    {
        "name": "Stolice i fiordy",
        "why": "Od miasta do fiordów",
        "stops": [
            {"city": "Copenhagen", "country": "Denmark", "nights": 2, "see": "Nyhavn"},
            {"city": "Oslo", "country": "Norway", "nights": 2, "see": "Opera"},
            {"city": "Bergen", "country": "Norway", "nights": 3, "see": "Fløyen", "by": "train"},
        ],
    },
    {
        "name": "Tam i z powrotem",
        "why": "x",
        "stops": [
            {"city": "Copenhagen", "country": "Denmark", "nights": 2, "see": "Nyhavn"},
            {"city": "Bergen", "country": "Norway", "nights": 3, "see": "Fløyen"},
            {"city": "Oslo", "country": "Norway", "nights": 2, "see": "Opera"},
        ],
    },
]


def plan_days(wrong: bool = False) -> list[dict]:
    def item(hour: str, place: str, **more) -> dict:
        return {"hour": hour, "what": f"Zwiedzanie: {place}", "place": place} | more

    move = item("15:00", "Port", ride="X1")
    days = [
        [item("15:00", "Nyhavn")],
        [item("10:00", "Tivoli")],
        [item("10:00", "Rosenborg"), *([] if wrong else [move])],
        [item("14:00", "Opera"), item("18:00", "Aker Brygge")],
        [item("08:00", "Oslo S", ride="X2"), item("16:00", "Bryggen")],
        [item("10:00", "Fløyen")],
        [item("10:00", "Troldhaugen")],
        [],
    ]
    return [
        {"day": str(START + n * DAY), "title": f"Dzień {n + 1}", "items": items}
        for n, items in enumerate(days)
    ]


async def test_route_from_ideas_to_the_plan(talk):  # noqa: F811
    first = {"origins": ["Warszawa"], "adults": 2, "budget": 9000}
    dates = {"departure_date": str(START), "return_date": str(START + 7 * DAY)}
    model = Script(
        lines=[
            call("update_trip_brief", changes=first | dates),
            call("propose_routes", routes=IDEAS),
            AIMessage("Którą trasę wybierasz?"),
            call("search_offers"),
            call(
                "propose_trip",
                cheapest_why="Najtaniej",
                sensible={"why": "Dobre noclegi"},
                comfortable={"why": "Lot zamiast promu", "rides": ["X9", "X9"]},
            ),
            call(
                "propose_trip",
                cheapest_why="Najtaniej",
                sensible={"why": "Dobre noclegi"},
                comfortable={"why": "Najlepsze noclegi"},
            ),
            AIMessage("Porównaj warianty"),
            AIMessage("Zapisane, chcesz plan?"),
            call("save_day_plan", days=plan_days(wrong=True)),
            call("save_day_plan", days=plan_days()),
            AIMessage("Plan gotowy"),
        ]
    )
    chat = talk(model, monthly_limit_per_user_usd=100, monthly_limit_usd=100)
    chat.service._engine = RouteEngine()
    view = (await chat.say("objazdówka po Skandynawii"))[-1]["view"]
    told = model.seen[2][-1].text
    assert "NOT SHOWN Tam i z powrotem: in a good order it is the same as Stolice i fiordy" in told
    assert f"a night on the way there leaves 1 of the 2 nights in {OSL}" in told
    assert "train 6h35, PRICE UNKNOWN" in told and "NOT in the sum" in told
    [routes] = [e["routes"] for e in view["entries"] if e["role"] == "routes"]
    [card] = routes["cards"]
    assert [s["city"] for s in card["stops"]] == [CPH, OSL, BGO]
    assert [s["nights_there"] for s in card["stops"]] == [None, 1, None]
    assert [(r["mode"], r["price"]) for r in card["rides"]] == [("ferry", "300"), ("train", None)]
    assert (card["lands_at"], card["leaves_from"], card["departure"]) == (
        "CPH",
        "BGO",
        "2027-05-08",
    )

    events = await chat.say("Wybieram trasę", route="R1")
    view = events[-1]["view"]
    assert "The route is in the note now and nothing is missing" in model.seen[3][-1].text
    assert [s["city"] for s in view["brief"]["route"]] == [CPH, OSL, BGO]
    answers = [m.text for m in model.seen[-1] if isinstance(m, ToolMessage)]
    assert f"== {CPH} to {OSL} on 2027-05-10 ==" in answers[2]
    assert "NIGHT ON BOARD" in answers[2]
    assert "WITHOUT the price of: train" in answers[2]
    assert "give one ride for each move, in order" in answers[3]
    [proposal] = [e["proposal"] for e in view["entries"] if e["role"] == "proposal"]
    assert "Nie udało się sprawdzić autobusów: Oslo – Bergen" in proposal["warnings"]
    cheapest = proposal["variants"][0]
    assert Decimal(cheapest["total_price"]) == 1700
    assert [s["city"] for s in (cheapest["stay"], *cheapest["more"])] == [CPH, OSL, BGO]
    assert "Kopenhaga – Oslo: noc w drodze" in cheapest["cautions"]
    assert "średnia ocena noclegów 8,2 zamiast 6,5" in proposal["variants"][1]["gains"]

    view = (await chat.say("Wybieram najtańszy", choice="cheapest"))[-1]["view"]
    assert view["chosen"]["kind"] == "cheapest"
    assert "X1 on 2027-05-10: ferry to Oslo" in model.seen[7][-1].text
    view = (await chat.say("tak, poproszę plan"))[-1]["view"]
    assert "Put every ride in the plan exactly once" in model.seen[-1][-3].text
    [plan] = [e["plan"] for e in view["entries"] if e["role"] == "plan"]
    towns = [d["town"] for d in plan["days"]]
    assert towns == [CPH, CPH, CPH, OSL, BGO, BGO, BGO, BGO]
    sailing = plan["days"][2]["items"][-1]
    assert (sailing["hour"], sailing["ride"]) == ("16:00", "ferry")
    assert sailing["what"] == "Prom: Kopenhaga – Oslo"
    assert "na miejscu o 09:00 następnego dnia" in sailing["note"]
    assert "Bergen" in plan["days"][4]["items"][1]["map_url"]
    assert "Oslo" in plan["days"][3]["items"][0]["map_url"]
    assert plan["days"][-1]["items"][-1]["what"] == "Odlot do domu, lotnisko BGO"

    pdf = await chat.client.get(f"/api/conversations/{chat.id}/pdf")
    assert pdf.status_code == 200
    assert "coala-kopenhaga-oslo-bergen-2027-05-08.pdf" in pdf.headers["content-disposition"]
    [listed] = (await chat.client.get("/api/conversations")).json()
    assert (listed["route"], listed["departure_date"]) == ([CPH, OSL, BGO], str(START))
    _, text = read(pdf.content)
    for words in ("Kopenhaga – Oslo – Bergen", "Prom", "Pociąg", "cena u przewoźnika"):
        assert words in text


async def test_nothing_is_planned_during_a_ride():
    found = await find_route_offers(RouteEngine(), BRIEF, print)
    chosen = found.suggestions["cheapest"]
    days = [PlanDay.model_validate(d) for d in plan_days()]
    assert len(with_towns(days, chosen)) == len(days)
    days[3].items[0].hour = "08:30"
    with pytest.raises(ValueError, match="is during the ferry"):
        with_towns(days, chosen)


async def test_other_hotels_on_a_route_leave_the_shown_ones_out(talk):  # noqa: F811
    changes = {
        "origins": ["Warszawa"],
        "adults": 2,
        "route": [s.model_dump(exclude_none=True) for s in ROUTE],
        "departure_date": str(START),
    }
    model = Script(
        lines=[
            call("update_trip_brief", changes=changes),
            call("search_offers"),
            call("propose_trip", cheapest_why="x", sensible=None, comfortable=None),
            call("show_more", what="stays"),
            AIMessage("Są inne"),
        ]
    )
    chat = talk(model, monthly_limit_per_user_usd=100, monthly_limit_usd=100)
    chat.service._engine = RouteEngine()
    await chat.say("Od 8 maja 2 noce w Kopenhadze, 2 w Oslo i trzy noce w Bergen")
    more = model.seen[-1][-1].text
    assert "New stays, none of them was on a card" in more
    assert "Oslo 8.2" in more and "Oslo 6.5" not in more


async def test_a_route_that_nobody_chose_is_not_searched_at_once(talk):  # noqa: F811
    changes = {
        "origins": ["Warszawa"],
        "adults": 2,
        "route": [s.model_dump(exclude_none=True) for s in ROUTE],
        "departure_date": str(START),
    }
    more = [*changes["route"][:-1], changes["route"][-1] | {"nights": 4}]
    model = Script(
        lines=[
            call("update_trip_brief", changes=changes),
            call("search_offers"),
            call("propose_routes", routes=IDEAS),
            AIMessage("Którą trasę wybierasz?"),
            call("update_trip_brief", changes={"route": more}),
            AIMessage("Dłużej w Bergen"),
        ]
    )
    chat = talk(model, monthly_limit_per_user_usd=100, monthly_limit_usd=100)
    chat.service._engine = RouteEngine()
    await chat.say("Do Kopenhagi, a powrót z Bergen")
    assert "The route is not settled" in model.seen[1][-1].text
    assert model.seen[2][-1].text.startswith("Not searched. The route is not settled")
    await chat.say("Noc dłużej w Bergen")
    assert model.seen[-1][-1].text.endswith("Complete: call search_offers.")


def test_pair_is_read_back_from_the_database():
    way = CPH, OSL, START + 2 * DAY
    stays = [
        StayOffer(
            provider="t",
            seller="B",
            total_price=100,
            currency="PLN",
            url="https://x",
            name=city,
            city=city,
            check_in=START,
            check_out=START + DAY,
        )
        for city in (CPH, OSL)
    ]
    pair = Pair(None, stays[0], more=(stays[1],), rides=(ride("bus", *way, 300, 90),))
    offers = {o.id: o for o in (*pair.stays, *pair.rides)}
    assert Pair.of(pair.ids, offers) == pair
    assert pair.total == 290


async def test_unknown_town_is_not_called_a_silent_source(talk):  # noqa: F811
    class Lost(RouteEngine):
        async def polish_name(self, city, country):
            raise PlaceError("Nieznane miejsce: Lofoty")

    note = {"origins": ["Warszawa"], "adults": 2, "departure_date": str(START)}
    note["return_date"] = str(START + 7 * DAY)
    lines = [call("update_trip_brief", changes=note), call("propose_routes", routes=IDEAS)]
    model = Script(lines=[*lines, AIMessage("Jeszcze raz")])
    chat = talk(model, monthly_limit_per_user_usd=100, monthly_limit_usd=100)
    chat.service._engine = Lost()
    await chat.say("Lofoty")
    told = model.seen[-1][-1].text
    assert "Nieznane miejsce: Lofoty" in told and told.endswith("Correct it.")
