"""Tours: the sources with recorded answers, the nights around a longer tour and the cards."""

from datetime import date, datetime, timedelta
from decimal import Decimal

import httpx
import pytest

from app.agent.compare import gains
from app.agent.finder import _contenders, find_offers, splits
from app.agent.plan_tools import PlanDay, build_plan, check_days, tour_days, with_both_ends
from app.agent.state import BriefChanges, LongTour, TripBrief
from app.agent.tour_card import TourCard
from app.agent.tour_tools import TourPick, _check_words, add_to_trip, remove_from_trip
from app.search.places import Place
from app.search.providers.base import PlaceError, ProviderError
from app.search.providers.nbp import Rates
from app.search.providers.tourradar import TourRadarTours
from app.search.providers.viator import ViatorTours
from app.search.schemas import Departure, TourDay, TourOffer, TourQuery
from app.search.tours import TourSearch, starts_here
from tests.conftest import load
from tests.test_agent_parts import BRIEF, END, START, FakeEngine, flight, stay

VIATOR = load("viator.json")
MARRAKESH = load("tourradar_marrakesh.json")


class Places:
    async def resolve(self, text: str) -> Place:
        if text == "BGY":
            return Place("BGY")
        return Place({"Rzym": "Rome", "Marrakesz": "Marrakesh"}.get(text, text), "x", 1.0, 1.0)


class Server:
    """An MCP server that answers by the name of the tool, whatever the order of questions."""

    def __init__(self, **answers) -> None:
        self.answers, self.calls = answers, []

    async def __call__(self, tool, arguments):
        self.calls.append((tool, arguments))
        answer = self.answers[tool]
        if isinstance(answer, Exception):
            raise answer
        return answer(arguments) if callable(answer) else answer


def viator(city: str, details="6874P164") -> Server:
    return Server(
        search_experiences=VIATOR[city], get_experience_details=VIATOR["details"][details]
    )


def tourradar(**answers) -> Server:
    recorded = {
        "search_tours": MARRAKESH["search"],
        "get_tour": MARRAKESH["tour"],
        "get_tour_dates": MARRAKESH["dates"],
    }
    return Server(**(recorded | answers))


def search(first: Server, second: Server | None = None) -> TourSearch:
    def bank(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"rates": [{"mid": 4.25}]})

    rates = Rates(httpx.AsyncClient(transport=httpx.MockTransport(bank)))
    return TourSearch(Places(), ViatorTours(first), TourRadarTours(second or tourradar(), rates))


def query(city="Barcelona", **changes) -> TourQuery:
    values = {"destination": city, "wish": "day trip", "start": START, "end": END}
    return TourQuery(**(values | changes))


async def test_day_trip_in_barcelona():
    server = viator("barcelona")
    found = await search(server).search(query(children_ages=[5]))
    assert [o.code for o in found.offers] == ["6874P164", "9866P81"]  # no ride from the airport
    trip = found.offers[0]
    assert (trip.price_per_person, trip.total_price) == (Decimal("340.62"), Decimal("1021.86"))
    assert (trip.days, trip.minutes, trip.rating, trip.reviews) == (1, 690, 4.9, 7807)
    assert "Lunch (unless upgrade selected)" in trip.excluded
    assert trip.meeting_point.startswith("Carrer de Martí")
    assert "{w}" not in trip.image_url
    assert server.calls[0][1]["searchTerm"] == "day trip Barcelona"
    assert server.calls[0][1]["currency"] == "PLN"


async def test_day_trip_from_rome_listed_under_another_city():
    found = await search(viator("rome")).search(query("Rzym"))
    assert len(found.offers) == 2
    assert not any(o.starts_elsewhere for o in found.offers)


async def test_length_of_the_tour_decides():
    one = await search(viator("nairobi")).search(query("Nairobi"))
    assert [o.code for o in one.offers] == ["368494P10"]
    longer = query("Nairobi", min_days=2, max_days=4)
    many = await search(viator("nairobi", "15254P2"), tourradar(search_tours={"tours": []})).search(
        longer
    )
    assert [(o.code, o.days, o.nights) for o in many.offers] == [("15254P2", 3, 2)]
    assert any("park fees" in text.lower() or "Park" in text for text in many.offers[0].excluded)


async def test_long_tour_has_a_price_for_every_date():
    wanted = query("Marrakesz", min_days=2, max_days=4)
    server = tourradar()
    found = await search(Server(search_experiences={"experiences": []}), server).search(wanted)
    [tour] = found.offers
    assert tour.price_per_person == Decimal("2405.50")  # 566 EUR at 4.25
    assert (tour.original_price, tour.original_currency) == (Decimal(566), "EUR")
    assert tour.total_on(date(2027, 5, 9)) == Decimal("4811.00")
    assert [d.title for d in tour.itinerary][0] == "Marrakesh - Boumalne Dades"
    asked = dict(server.calls)
    assert asked["search_tours"]["end_city"] == "Marrakesh"
    # A night in the city before the tour and one after it.
    assert asked["search_tours"]["departure"] == {"from": "2027-05-09", "to": "2027-05-13"}
    assert asked["get_tour_dates"]["room"] == "shared"


async def test_unknown_city_does_not_bring_tours_from_the_whole_world():
    lost = MARRAKESH["search"] | {"not_understood": [{"input": "Marrakesh"}]}
    engine = search(Server(search_experiences={"experiences": []}), tourradar(search_tours=lost))
    assert (await engine.search(query("Marrakesz", min_days=2, max_days=4))).offers == []


async def test_one_source_may_fail():
    down = Server(search_experiences=ProviderError("Viator is down"))
    found = await search(down).search(query("Marrakesz", min_days=2, max_days=4))
    assert (len(found.offers), found.warnings) == (1, ["Viator is down"])
    with pytest.raises(ProviderError, match="Viator is down"):
        await search(down).search(query())


async def test_same_question_is_answered_from_memory():
    server = viator("barcelona")
    engine = search(server)
    first, second = await engine.search(query()), await engine.search(query())
    assert first == second
    assert [tool for tool, _ in server.calls].count("search_experiences") == 1


async def test_tours_need_a_city():
    with pytest.raises(PlaceError):
        await search(viator("rome")).search(query("BGY"))


def tour(days=1, **changes) -> TourOffer:
    values = {
        "provider": "viator",
        "seller": "Viator",
        "total_price": Decimal(600),
        "currency": "PLN",
        "url": f"https://example.com/{days}",
        "code": "X1",
        "name": "Montserrat Day Trip from Barcelona",
        "people": 2,
        "price_per_person": Decimal(300),
        "days": days,
        "minutes": 690 if days == 1 else days * 1440,
        "starts_in": "Barcelona",
        "rating": 4.8,
        "reviews": 900,
    }
    return TourOffer(**(values | changes))


@pytest.mark.parametrize(
    ("name", "city", "here"),
    [
        ("Pompeii Day Trip from Rome", "Rome", True),
        ("Sahara Desert Tours 4days start From Fes to Marrakesh .", "Marrakesh", False),
        ("3 Days Sahara Desert Tour from Marrakech", "Marrakesh", True),
        ("Full-Day Dunajec Rafting and Zakopane Tour from Krakow", "Zakopane", False),
        ("Tenerife Whale Watching", "Tenerife", True),
    ],
)
def test_where_the_tour_starts(name, city, here):
    assert starts_here(tour(name=name, starts_in="Pompeii"), city) is here


def test_nights_around_a_tour():
    safari = tour(3)
    first, last = splits(flight(100), BRIEF, safari)
    may = lambda n: date(2027, 5, n)  # noqa: E731
    assert first == ((may(8), may(9)), (may(11), may(15)))
    assert last == ((may(8), may(12)), (may(14), may(15)))
    on = Departure(day=may(10), price_per_person=Decimal(1))
    assert splits(None, BRIEF, tour(3, departures=[on])) == [
        ((may(8), may(10)), (may(12), may(15)))
    ]
    assert len(splits(None, BRIEF, tour(6))) == 1
    assert splits(None, BRIEF, tour(7)) == []


def test_nobody_starts_a_safari_on_the_morning_of_landing():
    night = flight(100)
    night.outbound[-1].arrival = datetime(2027, 5, 9, 3, 30)
    assert night.dates[0] == START
    assert splits(night, BRIEF, tour(3))[0][0] == (START, date(2027, 5, 10))


async def test_tour_replaces_a_part_of_the_stay():
    def nights(price: int, rating: float, start: int, end: int):
        return stay(price, rating, 4, date(2027, 5, start), date(2027, 5, end))

    stays = [nights(100, 9, 8, 9), nights(50, 5, 8, 9), nights(400, 9, 11, 15)]
    stays += [nights(500, 9, 8, 12), nights(10, 9, 14, 15)]
    engine = FakeEngine([flight(1000)], stays)
    safari = tour(3)
    found = await find_offers(engine, BRIEF, print, safari)
    cheapest = found.suggestions["cheapest"]
    assert cheapest.total == 1000 + 600 + 50 + 400
    assert cheapest.dates == (START, END)
    assert found.suggestions["sensible"].total == 1000 + 600 + 100 + 400
    assert len({(q.check_in, q.check_out) for q in engine.stay_queries}) == 4
    assert gains(found.suggestions["sensible"], cheapest) == [
        "przed wycieczką: ocena gości 9 zamiast 5"
    ]


def test_stay_by_the_beach_is_not_lost_before_a_tour():
    stays = [stay(price, 9, 4).model_copy(update={"name": f"H{price}"}) for price in range(1, 9)]
    by_the_beach = stay(900, 9, 4).model_copy(update={"beach_m": 100})
    near = BRIEF.model_copy(update={"near": ["beach"]})
    assert by_the_beach in _contenders([*stays, by_the_beach], near)
    assert by_the_beach not in _contenders([*stays, by_the_beach], BRIEF)


def card(number="T1", offer=None, **words) -> TourCard:
    words = {"name": "Montserrat", "why": "Blisko"} | words
    return TourCard.of(offer or tour(), number, **words)


def state(*cards: TourCard, brief=BRIEF, **more) -> dict:
    tours = {c.number: c.model_dump(mode="json") for c in cards}
    return {"brief": brief.model_dump(mode="json"), "tours": tours, **more}


def test_day_tour_counts_in_the_budget():
    text, update = add_to_trip(state(card()), "T1", Decimal(4500))
    assert update == {"outings": ["T1"]}
    assert "cost 5100 PLN, OVER budget by 100 PLN" in text
    assert remove_from_trip(state(card(), **update), "T1")[1] == {"outings": []}
    assert add_to_trip(state(card(why="")), "T1", None)[1] == {}
    assert add_to_trip(state(), "T9", None)[1] == {}


def test_long_tour_changes_the_note():
    text, update = add_to_trip(state(card(offer=tour(3))), "T1", None)
    assert "Call search_offers" in text
    assert update["found"] == {}
    brief = TripBrief.model_validate(update["brief"])
    assert (brief.tour.days, brief.tour.name) == (3, "Montserrat")
    assert brief.updated(BriefChanges(budget=9000)).tour
    assert brief.updated(BriefChanges(return_date=date(2027, 5, 16))).tour is None
    assert remove_from_trip(update, "T1")[1]["brief"]["tour"] is None
    assert "room for 6 days" in add_to_trip(state(card(offer=tour(7))), "T1", None)[0]


def test_costs_cannot_be_hidden_or_made_up():
    offer = tour(excluded=["Park entrance fees: 200 USD per person", "Tips"])

    def check(**words):
        values = {"number": "T1", "name": "Safari", "why": "Mała grupa"} | words
        _check_words(TourPick(**values), card(offer=offer))

    with pytest.raises(ValueError, match="does not include: Park entrance"):
        check()
    with pytest.raises(ValueError, match="does not give the amount"):
        check(extra="Wstęp do parku, około 80 USD")
    with pytest.raises(ValueError, match="no prices"):
        check(extra="Wstęp do parku", why="Tylko 300 zł za osobę")
    check(extra="Wstęp do parku, 200 USD od osoby")


def test_code_warns_about_weak_tours():
    weak = card(offer=tour(rating=3.6, reviews=4, private=True))
    assert len(weak.warnings) == 3
    assert card().warnings == []


def day(number: int, *items: dict) -> PlanDay:
    return PlanDay(day=date(2027, 5, number), title="Dzień", items=list(items))


FIRST, LAST = datetime(2027, 5, 8, 10), datetime(2027, 5, 10, 20)
TRIP = {"hour": "08:00", "what": "Wycieczka", "place": "Montserrat", "tour": "T1"}
DINNER = {"hour": "20:00", "what": "Kolacja", "place": "Barceloneta"}


@pytest.mark.parametrize(
    ("middle", "last", "problem"),
    [
        ([DINNER], [], "exactly once"),
        ([TRIP | {"tour": "T7"}], [], "not in the trip"),
        ([TRIP, DINNER | {"hour": "15:00"}], [], "until 19:30"),
        ([DINNER], [TRIP | {"hour": "10:00"}], "they leave earlier"),
    ],
)
def test_plan_with_a_day_tour_is_checked(middle, last, problem):
    days = [day(8), day(9, *middle), day(10, *last)]
    with pytest.raises(ValueError, match=problem):
        check_days(days, FIRST, LAST, {}, {"T1": card()})


def test_plan_shows_the_tour_as_the_seller_does():
    days = [day(8), day(9, TRIP, DINNER), day(10)]
    outings = {"T1": card(offer=tour(meeting_point="Carrer 21, Spain"))}
    check_days(days, FIRST, LAST, {}, outings)
    shown = build_plan(days, {}, "Barcelona", None, outings, {})["days"][1]["items"][0]
    assert (shown["what"], shown["place"]) == ("Montserrat", "Carrer 21, Spain")
    assert "11 h 30 min" in shown["note"]


def test_missing_days_of_the_flights_are_added_and_repeats_found():
    days = with_both_ends([day(9, DINNER)], FIRST, LAST)
    assert [(d.day.day, len(d.items)) for d in days] == [(8, 0), (9, 1), (10, 0)]
    check_days(days, FIRST, LAST, {}, {})
    late = datetime(2027, 5, 11, 20)
    with pytest.raises(ValueError, match="days are missing: 2027-05-10"):
        check_days(with_both_ends([day(9, DINNER)], FIRST, late), FIRST, late, {}, {})
    twice = with_both_ends([day(9, DINNER), day(10, DINNER)], FIRST, late)
    with pytest.raises(ValueError, match="Repeated: .* on 2027-05-10, already on 2027-05-09"):
        check_days(twice, FIRST, late, {}, {})
    twice = with_both_ends([day(9, DINNER), day(10, DINNER | {"again": True})], FIRST, late)
    check_days(twice, FIRST, late, {}, {})


async def test_code_writes_the_days_of_a_long_tour():
    told = [TourDay(title=f"Etap {n}", meals="Breakfast, Dinner") for n in (1, 2, 3)]
    stays = [stay(1, 9, 4, START, date(2027, 5, 9)), stay(1, 9, 4, date(2027, 5, 11), END)]
    engine = FakeEngine([flight(1)], stays)
    found = await find_offers(engine, BRIEF, print, tour(3, itinerary=told))
    away = tour_days(found.suggestions["cheapest"], "Safari")
    assert list(away) == [date(2027, 5, 9) + timedelta(days=n) for n in range(3)]
    days = [day(8), *(day(n, DINNER | {"again": True}) for n in (12, 13, 14)), day(15)]
    last = datetime(2027, 5, 15, 8)
    check_days(days, FIRST, last, {}, {}, away)
    plan = build_plan(days, {}, "Barcelona", None, {}, away)["days"]
    assert [d["day"][-2:] for d in plan] == ["08", "09", "10", "11", "12", "13", "14", "15"]
    assert plan[1]["title"] == "Safari, dzień 1 z 3"
    assert plan[1]["items"][0]["note"] == "W cenie: śniadanie, kolacja"


def test_long_tour_is_a_part_of_the_note():
    note = LongTour(number="T1", offer_id=tour().id, name="Safari", days=3)
    saved = BRIEF.model_copy(update={"tour": note}).model_dump(mode="json")
    assert TripBrief.model_validate(saved).tour == note
