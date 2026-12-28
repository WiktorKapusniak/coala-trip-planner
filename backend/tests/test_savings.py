"""What makes a trip over the budget cheaper: the prices, the cards and their buttons."""

from datetime import date, datetime, timedelta
from decimal import Decimal

from langchain_core.messages import AIMessage, ToolMessage

from app.agent.period import Period
from app.agent.savings import Saving, find_savings, with_saving
from app.agent.savings_tools import _describe
from app.agent.stand_in import StandInModel
from app.agent.state import Stop, TripBrief
from app.search.airports import airports_of, located
from app.search.engine import NearbyFare, SearchEngine
from app.search.places import Place
from app.search.providers.base import ProviderError
from app.search.providers.kiwi import KiwiFlights, around
from app.search.schemas import FlightOffer, FlightQuery, FlightResults, Segment, StayResults
from tests.conftest import WARSAW, FakeTool
from tests.test_agent_parts import stay
from tests.test_chat import NOTE, SENTENCE, Script, call, talk  # noqa: F401
from tests.test_routes import AIRPORTS, BGO, CPH, IDEAS, OSL, RouteEngine, ride

DAY = timedelta(days=1)
START = date(2027, 5, 8)
JUNE, JULY = date(2027, 6, 12), date(2027, 7, 10)
LIMITS = {"monthly_limit_per_user_usd": 100, "monthly_limit_usd": 100}
ROUTE = [Stop(city=CPH, nights=2), Stop(city=OSL, nights=2), Stop(city=BGO, nights=3)]
CITY = TripBrief(
    origins=["Warszawa"],
    destination="Barcelona",
    departure_date=START,
    return_date=START + 7 * DAY,
    adults=2,
    budget=3000,
)
TOUR = CITY.model_copy(update={"destination": CPH, "route": ROUTE})


def fly(price: int, start: str, end: str, day: date, back: date | None = None) -> FlightOffer:
    def leg(a: str, b: str, on: date) -> list[Segment]:
        leaves = datetime(on.year, on.month, on.day, 10)
        return [
            Segment(
                carrier="LOT",
                flight_number=f"LO{a}{b}",
                from_airport=a,
                to_airport=b,
                departure=leaves,
                arrival=leaves + timedelta(hours=2),
            )
        ]

    return FlightOffer(
        provider="kiwi",
        seller="Kiwi.com",
        total_price=price,
        currency="PLN",
        url="https://kiwi.com/x",
        outbound=leg(start, end, day),
        inbound=leg(end, start, back) if back else [],
    )


class CityEngine:
    """A week in Barcelona for 2000 with flights and 300 a night. Everything can be changed."""

    def __init__(self) -> None:
        self.asked, self.stay_queries = [], []
        self.price = {START: 2000, JUNE: 1000, JULY: 1200}
        self.night = {5: 300, 6: 300, 7: 500}
        self.nearby = [NearbyFare("Krakow", "Poland", "KRK", 250, self._fly(1400, START, 7))]
        self.silent = False

    def _fly(self, price: int, day: date, nights: int) -> FlightOffer:
        return fly(price, "WAW", "BCN", day, day + nights * DAY)

    async def check_place(self, text):
        return text

    async def polish_name(self, city, country):
        return {"Krakow": "Kraków, Polska", "Berlin": "Berlin, Niemcy"}[city]

    async def flights(self, query, compare=True, google=True):
        self.asked.append(query)
        price = self.price[query.departure_date] - 600 * (query.origins == ["Kraków"])
        return FlightResults(offers=[self._fly(price, query.departure_date, query.nights)])

    async def fares(self, query):
        self.wide = query
        if self.silent:
            raise ProviderError("Kiwi chwilowo nie odpowiada")
        days = [START + DAY, START, JUNE + DAY, JUNE, JULY]
        prices = [self.price.get(d, 1500) for d in days]
        return [self._fly(p, d, 7) for p, d in zip(prices, days, strict=True)]

    async def fares_nearby(self, query, homes, back=False):
        return self.nearby

    async def stays(self, query, around=None):
        self.stay_queries.append(query)
        price = self.night[query.check_in.month] * query.nights
        found = stay(price, 8.4, start=query.check_in, end=query.check_out)
        return StayResults(offers=[found], price_floor_confirmed=True, airbnb_url="https://a.pl")


async def savings(engine, trip, **more):
    return await find_savings(engine, trip, lambda text: None, **more)


async def test_each_change_is_compared_with_the_trip_as_it_is():
    engine = CityEngine()
    found = await savings(engine, CITY)
    assert found.total_price == 2000 + 7 * 300
    # Two nights less, a flight in June for half the price, and one from Kraków.
    alone = {c.kinds[0]: c for c in found.cards if len(c.kinds) == 1}
    assert {k: (c.saved, c.total_price, c.over_budget) for k, c in alone.items()} == {
        "when": (1000, 3100, 100),
        "shorter": (600, 3500, 500),
        "airport": (600, 3500, 500),
    }
    when, airport = alone["when"], alone["airport"]
    assert (when.departure, when.back) == (JUNE, JUNE + 7 * DAY)
    assert (airport.city, airport.airport, airport.km) == ("Kraków", "KRK", 250)
    # None of them is enough, so all three are priced together and not added up.
    [together] = [c for c in found.cards if len(c.kinds) == 3]
    assert (together.total_price, together.over_budget) == (400 + 5 * 300, None)
    assert (together.departure, together.back) == (JUNE, JUNE + 5 * DAY)
    assert (found.useless, found.unknown) == ([], [])
    # The trip now, five nights, and all together. The other prices came with the wide questions.
    assert len(engine.asked) == 3
    # The same week in the same town is asked about once.
    assert len({q.model_dump_json() for q in engine.stay_queries}) == len(engine.stay_queries)


async def test_changes_together_are_left_out_when_one_is_enough():
    found = await savings(CityEngine(), CITY.model_copy(update={"budget": 3200}))
    assert all(len(card.kinds) == 1 for card in found.cards)


async def test_dear_hotels_take_away_a_cheap_flight():
    engine = CityEngine()
    engine.night[6] = 450
    found = await savings(engine, CITY)
    assert "when" in found.useless
    assert not any("when" in card.kinds for card in found.cards)


async def test_far_airport_has_to_save_more_than_the_way_there():
    engine = CityEngine()
    # 250 km there and back for two people cost about 250 PLN.
    engine.nearby = [NearbyFare("Krakow", "Poland", "KRK", 250, fly(1700, "KRK", "BCN", START))]
    found = await savings(engine, CITY)
    assert "airport" in found.useless


async def test_silent_source_is_not_called_a_lack_of_savings():
    engine = CityEngine()
    engine.silent = True
    found = await savings(engine, CITY)
    assert (found.unknown, found.useless) == (["when"], [])


async def test_weekend_does_not_get_shorter():
    trip = CITY.model_copy(update={"return_date": START + 2 * DAY})
    found = await savings(CityEngine(), trip)
    kinds = [*found.useless, *found.unknown, *(k for c in found.cards for k in c.kinds)]
    assert "shorter" not in kinds


async def test_other_time_leaves_the_time_from_the_note():
    engine = CityEngine()
    may = Period(first=date(2027, 5, 1), last=date(2027, 6, 30))
    found = await savings(engine, CITY.model_copy(update={"period": may}))
    [when] = [c for c in found.cards if c.kinds == ["when"]] or [None]
    # June is in the note already, so only July is another time, and its hotels are dear.
    assert when is None
    assert "when" in found.useless
    assert engine.wide.latest == START + 97 * DAY


async def test_night_in_the_plane_does_not_make_the_trip_longer():
    engine = CityEngine()

    async def fares(query):
        return [engine._fly(900, JUNE, 8)]

    engine.fares = fares
    found = await savings(engine, CITY.model_copy(update={"budget": None}))
    [when] = [c for c in found.cards if c.kinds == ["when"]]
    assert (when.back - when.departure).days == 7
    assert when.total_price == 1000 + 7 * 300


async def test_trip_by_car_compares_stays_four_weeks_away():
    engine = CityEngine()
    engine.night |= {4: 200}
    trip = CITY.model_copy(update={"transport": "own", "origins": []})
    found = await savings(engine, trip)
    [when] = [c for c in found.cards if c.kinds == ["when"]]
    assert (when.departure, when.flight_price) == (START - 28 * DAY, None)
    assert "airport" not in [*found.useless, *found.unknown]


class CheaperRoutes(RouteEngine):
    """Three towns, and in June every flight costs 50 less."""

    async def flights(self, query, compare=True, google=True):
        found = await super().flights(query, compare, google)
        for offer in found.offers:
            if query.departure_date.month == 6:
                offer.total_price -= Decimal(200)
        return found

    async def fares(self, query):
        return [fly(300, "WAW", AIRPORTS[query.destination], JUNE, JUNE + 7 * DAY)]

    async def fares_nearby(self, query, homes, back=False):
        a, b = ("BGO", "GDN") if back else ("GDN", "CPH")
        fare = fly(20, a, b, query.departure_date)
        return [NearbyFare("Gdansk", "Poland", "GDN", 285, fare)]

    async def polish_name(self, city, country):
        return "Gdańsk, Polska" if city == "Gdansk" else await super().polish_name(city, country)

    async def rides(self, query, quick=False):
        self.moves = [*getattr(self, "moves", []), (query.start, query.end)]
        if (query.start, query.end) == (CPH, BGO):
            return [ride("train", CPH, BGO, query.day, 900, None)], []
        return await super().rides(query, quick)


async def test_route_leaves_out_the_stop_the_model_named():
    engine = CheaperRoutes()
    found = await savings(engine, TOUR.model_copy(update={"budget": 9000}), skip="Oslo")
    [shorter] = [c for c in found.cards if c.kinds == ["shorter"]]
    assert [stop.city for stop in shorter.route] == [CPH, BGO]
    assert (shorter.left_out, (shorter.back - shorter.departure).days) == (OSL, 5)
    # Nobody sells the train to Bergen online, so its likely price is in the sum and it is said.
    assert shorter.guessed_ride == "Kopenhaga – Bergen"
    # Only the two towns that became neighbours need a new question.
    assert engine.moves == [(CPH, OSL), (OSL, BGO), (CPH, BGO)]
    [airport] = [c for c in found.cards if c.kinds == ["airport"]]
    assert (airport.city, airport.flight_price) == ("Gdańsk", 40)
    [when] = [c for c in found.cards if c.kinds == ["when"]]
    assert (when.departure, len(when.route)) == (JUNE, 3)


async def test_route_keeps_its_ends_when_the_model_names_nothing():
    found = await savings(CheaperRoutes(), TOUR)
    left_out = {card.left_out for card in found.cards} - {None}
    assert left_out == {OSL}


async def test_family_sees_the_holidays_next_to_cheaper_school_days():
    """11-25 June was offered to a family with children at school without a word about it."""
    july = {"departure_date": JULY, "return_date": JULY + 7 * DAY}
    family = CITY.model_copy(update=july | {"children_ages": [6, 9]})
    august = date(2027, 8, 7)
    engine = CityEngine()
    engine.night[8] = 450

    async def fares(query):
        days = {JUNE: 1000, START: 900, august: 1100}
        return [engine._fly(price, day, 7) for day, price in days.items()]

    engine.fares, engine.price[august] = fares, 1100
    found = await savings(engine, family)
    times = {c.departure: c.lessons_lost for c in found.cards if c.kinds == ["when"]}
    assert times == {START: 5, august: 0}
    # The main button is on the first card, and the school days save more.
    assert found.cards[0].lessons_lost == 0 and found.cards[-1].departure == START
    assert found.cards[-1].saved > found.cards[0].saved
    told = {
        line.split(" | ")[1][:10]: line for line in _describe(found).splitlines() if " | " in line
    }
    assert "NO LESSONS LOST" in told[str(august)] and "SCHOOL TIME" in told[str(START)]
    # School days within the budget do not hide what the other changes give together.
    found = await savings(engine, family.model_copy(update={"budget": 3200}))
    assert found.cards[-1].over_budget is None and found.cards[-1].lessons_lost == 5
    [together] = [c for c in found.cards if len(c.kinds) > 1]
    assert (together.departure, together.lessons_lost) == (august, 0)
    # Without children the cheapest time is enough.
    found = await savings(engine, CITY.model_copy(update=july))
    [card] = [c for c in found.cards if c.kinds == ["when"]]
    assert (card.departure, card.lessons_lost) == (START, 0)


async def test_loop_gets_shorter_where_they_stay_the_longest():
    """Without the town in the middle the first and the last stop would be the same one."""
    stops = [Stop(city=CPH, nights=2), Stop(city=OSL, nights=3), Stop(city=CPH, nights=2)]
    found = await savings(CheaperRoutes(), TOUR.model_copy(update={"route": stops}))
    assert "shorter" not in found.unknown
    for card in found.cards:
        assert card.left_out is None
        if card.kinds == ["shorter"]:
            assert [s.city for s in card.route] == [CPH, OSL, CPH]


def test_note_after_a_change():
    period = {"first": "2027-05-01", "last": "2027-05-31"}
    loose = CITY.model_copy(update={"period": Period(**period), "nights": 7, "flex_days": 12})
    card = {"saved": 1, "total_price": 1, "flight_price": 1, "stay_price": 1}
    june = Saving(kinds=["when"], departure=JUNE, back=JUNE + 7 * DAY, **card)
    note = with_saving(loose, june)
    assert (note.departure_date, note.return_date, note.period) == (JUNE, JUNE + 7 * DAY, None)
    # Another airport or fewer nights keep the loose time, so the search may find better days.
    airport = Saving(
        kinds=["airport"], departure=START, back=START + 7 * DAY, city="Kraków", **card
    )
    note = with_saving(loose, airport)
    assert (note.origins, note.period, note.nights) == (["Kraków"], loose.period, 7)
    short = Saving(kinds=["shorter"], departure=START, back=START + 5 * DAY, **card)
    note = with_saving(loose, short)
    assert (note.nights, (note.return_date - note.departure_date).days) == (5, 5)
    route = Saving(
        kinds=["shorter"], departure=START, back=START + 5 * DAY, route=[ROUTE[0], ROUTE[2]], **card
    )
    note = with_saving(TOUR, route)
    assert ([s.city for s in note.route], note.return_date) == ([CPH, BGO], START + 5 * DAY)


def with_cheap_june(engine) -> None:
    cheap = CityEngine()
    cheap.price[JUNE] = 100
    engine.hotels = [*engine.hotels, stay(1500, 8.2, start=JUNE, end=JUNE + 7 * DAY)]
    for name in ("fares", "fares_nearby", "polish_name"):
        setattr(engine, name, getattr(cheap, name))


async def test_button_changes_the_note_and_old_cards_do_nothing(talk):  # noqa: F811
    model = Script(
        lines=[
            call("update_trip_brief", changes=NOTE | {"budget": 1000}),
            call("search_offers"),
            call("propose_trip", cheapest_why="x", sensible=None, comfortable=None),
            call("find_savings"),
            AIMessage("Weź czerwiec"),
            AIMessage("Szukam"),
            AIMessage("Te ceny są stare"),
        ]
    )
    chat = talk(model, **LIMITS)
    with_cheap_june(chat.engine)
    view = (await chat.say("hej"))[-1]["view"]
    answers = [m.text for m in model.seen[-1] if isinstance(m, ToolMessage)]
    assert "Call find_savings now" in answers[2]
    assert [e["role"] for e in view["entries"]] == ["user", "proposal", "savings", "assistant"]
    cards = view["entries"][2]["savings"]["cards"]
    assert cards and cards[0]["number"] == "C1"
    assert "C1 " in answers[3] and "SAVES about" in answers[3]

    [when] = [c for c in cards if c["kinds"] == ["when"]]
    view = (await chat.say("Zbijam cenę", saving=when["number"]))[-1]["view"]
    assert view["brief"]["departure_date"] == str(JUNE)
    assert view["search_needed"] is True
    assert "The change is in the note now and nothing is missing" in model.seen[5][-1].text
    # The note has changed, so the other cards are for another trip.
    view = (await chat.say("Zbijam cenę", saving="C1"))[-1]["view"]
    assert "not the one this change was priced for" in model.seen[6][-1].text
    assert view["brief"]["departure_date"] == str(JUNE)


async def test_route_that_is_not_in_the_note_yet(talk):  # noqa: F811
    first = {"origins": ["Warszawa"], "adults": 2, "budget": 1500}
    dates = {"departure_date": str(START), "return_date": str(START + 7 * DAY)}
    model = Script(
        lines=[
            call("update_trip_brief", changes=first | dates),
            call("propose_routes", routes=IDEAS[:1]),
            call("find_savings", route="R1", skip="Oslo, Norwegia"),
            AIMessage("Co wybierasz?"),
            AIMessage("Szukam"),
        ]
    )
    chat = talk(model, **LIMITS)
    chat.service._engine = CheaperRoutes()
    view = (await chat.say("objazdówka"))[-1]["view"]
    assert "Call find_savings with route R1" in model.seen[2][-1].text
    [entry] = [e for e in view["entries"] if e["role"] == "savings"]
    [shorter] = [c for c in entry["savings"]["cards"] if c["kinds"] == ["shorter"]]
    assert view["brief"]["route"] == []
    view = (await chat.say("Zbijam cenę", saving=shorter["number"]))[-1]["view"]
    assert [s["city"] for s in view["brief"]["route"]] == [CPH, BGO]
    assert view["brief"]["return_date"] == str(START + 5 * DAY)


async def test_check_runs_by_itself_once_for_a_trip(talk):  # noqa: F811
    cards = call("propose_trip", cheapest_why="x", sensible=None, comfortable=None)
    model = Script(
        lines=[
            call("update_trip_brief", changes=NOTE | {"budget": 1000}),
            call("search_offers"),
            cards,
            call("find_savings"),
            cards.model_copy(update={"id": "again"}),
            AIMessage("ok"),
        ]
    )
    chat = talk(model, **LIMITS)
    with_cheap_june(chat.engine)
    await chat.say("hej")
    answers = [m.text for m in model.seen[-1] if isinstance(m, ToolMessage)]
    assert ["Call find_savings" in text for text in answers] == [False, False, True, False, False]
    # The cards after the savings used to bring up only the days nearby.
    assert "Of the dates speak first about C1 another time" in answers[-1]


async def test_silent_sources_do_not_end_the_talk(talk):  # noqa: F811
    model = Script(
        lines=[
            call("update_trip_brief", changes=NOTE | {"budget": 1000}),
            call("find_savings"),
            AIMessage("Spróbuję później"),
        ]
    )
    chat = talk(model, **LIMITS)

    async def silent(*_, **__):
        raise ProviderError("Kiwi chwilowo nie odpowiada")

    chat.engine.flights = silent
    view = (await chat.say("hej"))[-1]["view"]
    assert "do NOT say that nothing cheaper exists" in model.seen[-1][-1].text
    assert [e["role"] for e in view["entries"]] == ["user", "assistant"]


async def test_stand_in_checks_a_trip_over_the_budget(talk):  # noqa: F811
    chat = talk(StandInModel(), "stand-in")
    with_cheap_june(chat.engine)
    view = (await chat.say(SENTENCE.replace("2000 zł", "1000 zł")))[-1]["view"]
    assert "savings" in [e["role"] for e in view["entries"]]


def itinerary(price: int, start: tuple[str, str, str], end: tuple[str, str, str]) -> dict:
    def leg(a, b, day: str) -> dict:
        segment = {
            "carrierName": "LOT",
            "flightNumber": "LO 1",
            "from": a[0],
            "fromCity": a[1],
            "fromCountry": a[2],
            "to": b[0],
            "toCity": b[1],
            "toCountry": b[2],
            "departureTime": f"{day}T10:00:00",
            "arrivalTime": f"{day}T12:00:00",
        }
        return {"segments": [segment]}

    return {
        "price": price,
        "bookingUrl": "https://kiwi.com/x",
        "outbound": leg(start, end, "2027-05-08"),
        "inbound": leg(end, start, "2027-05-15"),
    }


async def test_one_question_covers_the_airports_around_home():
    rome = ("FCO", "Rome", "Italy")
    towns = {
        "WMI": ("Warsaw", "Poland"),
        "KRK": ("Krakow", "Poland"),
        "BER": ("Berlin", "Germany"),
        "KLR": ("Kalmar", "Sweden"),
    }
    found = [itinerary(500, (code, *town), rome) for code, town in towns.items()]
    tool = FakeTool({"itineraries": found})

    class Places:
        async def resolve(self, text):
            return {"Warszawa": WARSAW, "Rzym": Place("Rome", "Italy", 41.9, 12.5)}[text]

    engine = SearchEngine(Places(), KiwiFlights(tool), None)
    query = FlightQuery(
        origins=["Warszawa"],
        destination="Rzym",
        departure_date=START,
        return_date=START + 7 * DAY,
    )
    fares = await engine.fares_nearby(query, ["Warszawa"])
    # Modlin is their own airport, and nobody goes to Rome through Sweden.
    assert [fare.airport for fare in fares] == ["KRK", "BER"]
    [asked] = tool.calls
    assert asked["flyFrom"] == "52.23-21.01-350km"
    assert asked["allow_overnight_stopovers"] is False


def test_code_of_an_airport_has_a_place_on_the_map():
    modlin = located(Place("WMI"))
    assert around(modlin, 350).name.startswith("52.4")
    assert "WAW" in airports_of(Place("Warsaw", None, modlin.latitude, modlin.longitude))
    assert located(WARSAW) is WARSAW
