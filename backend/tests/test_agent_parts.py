"""The parts of the agent that need neither a model nor a database."""

import asyncio
import uuid
from datetime import date, datetime
from decimal import Decimal

import httpx
import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse

from app.agent.compare import cautions, gains
from app.agent.costs import STAND_IN, cost_usd
from app.agent.finder import Found, Pair, best_left, find_offers, is_shared, pair_up, suggest
from app.agent.guard import Guard
from app.agent.model import build_model, choose_model
from app.agent.stand_in import read_trip
from app.agent.state import BriefChanges, TripBrief
from app.agent.tools import _check_standard, _nearby_line, describe
from app.config import Settings
from app.search.places import Place
from app.search.providers.base import PlaceError, ProviderError
from app.search.providers.beaches import Beaches, nearest
from app.search.providers.sights import Sight
from app.search.schemas import (
    FlightOffer,
    FlightResults,
    PriceSource,
    Segment,
    StayOffer,
    StayResults,
    TourOffer,
    TourResults,
)

START, END = date(2027, 5, 8), date(2027, 5, 15)
BRIEF = TripBrief(
    origins=["Warszawa"],
    destination="Barcelona",
    departure_date=START,
    return_date=END,
    adults=2,
    budget=5000,
)


def flight(price: int, stops: int = 0, hour: int = 9, start: date = START, end: date = END):
    def leg(day: date, a: str, b: str) -> list[Segment]:
        return [
            Segment(
                carrier="LOT",
                flight_number=f"LO{price}{i}",
                from_airport="MUC" if i else a,
                to_airport="MUC" if i < stops else b,
                departure=datetime(day.year, day.month, day.day, hour + i),
                arrival=datetime(day.year, day.month, day.day, hour + i + 1),
            )
            for i in range(stops + 1)
        ]

    return FlightOffer(
        provider="kiwi",
        seller="Kiwi.com",
        total_price=Decimal(price),
        currency="PLN",
        url="https://kiwi.com/x",
        outbound=leg(start, "WAW", "BCN"),
        inbound=leg(end, "BCN", "WAW"),
    )


def stay(price: int, rating: float, stars: int = 3, start: date = START, end: date = END):
    return StayOffer(
        provider="trivago",
        seller="Booking.com",
        total_price=Decimal(price),
        currency="PLN",
        url="https://trivago.com/x",
        name=f"Hotel {price}",
        check_in=start,
        check_out=end,
        rating=rating,
        reviews=500,
        stars=stars,
    )


def fresh(offers):
    """Every search saves new offers, so each answer needs new ids."""
    return [o.model_copy(update={"id": uuid.uuid4()}) for o in offers]


class FakeEngine:
    """Answers like the search engine, from prepared offers."""

    def __init__(self, flights, stays, nearby=()) -> None:
        self.offers, self.hotels, self.nearby = flights, stays, list(nearby)
        self.trips: list[TourOffer] = []
        self.outskirts: list[StayOffer] = []
        self.sights: dict[str, Sight] = {}
        self.flight_queries, self.stay_queries, self.tour_queries = [], [], []
        self.asked = asyncio.Event()

    async def check_place(self, text: str) -> str:
        if text == "Kreta":
            raise PlaceError("Kreta to duża wyspa, a potrzebne jest miasto")
        return text

    async def tours(self, query) -> TourResults:
        self.tour_queries.append(query)
        return TourResults(offers=[t for t in self.trips if t.days <= query.max_days])

    async def flights(self, query, compare=True) -> FlightResults:
        self.flight_queries.append(query)
        self.asked.set()
        if query.nights_tolerance:
            return FlightResults(offers=fresh([*self.offers, *self.nearby]))
        most = 9 if query.max_stops is None else query.max_stops
        fits = [o for o in self.offers if len(o.outbound) <= most + 1]
        return FlightResults(offers=fresh(fits))

    async def sight(self, name: str, town: str) -> Sight:
        return self.sights.get(name, Sight())

    async def points_around(self, destination: str) -> list:
        return [(41.4, 2.2)]

    async def stays(self, query, around=None) -> StayResults:
        self.stay_queries.append(query)
        self.around = around
        if isinstance(self.hotels, Exception):
            raise self.hotels
        fits = [
            h
            for h in (self.outskirts if around == (41.4, 2.2) else self.hotels)
            if (h.check_in, h.check_out) == (query.check_in, query.check_out)
            and h.rating >= float(query.min_rating or 0)
            and h.stars >= (query.min_stars or 0)
        ]
        return StayResults(
            offers=fresh(fits), price_floor_confirmed=True, airbnb_url="https://airbnb.pl"
        )


FLIGHTS = [flight(400, stops=1, hour=4), flight(600), flight(900)]
STAYS = [stay(1000, 6.0), stay(1500, 8.2), stay(3000, 9.0, stars=4)]


async def test_three_variants_get_better_and_more_expensive():
    engine = FakeEngine(FLIGHTS, STAYS)
    steps: list[str] = []
    found = await find_offers(engine, BRIEF, steps.append)
    totals = {kind: pair.total for kind, pair in found.suggestions.items()}
    assert totals == {"cheapest": 1400, "sensible": 2100, "comfortable": 3600}
    assert len(steps) == 2


async def test_far_place_gets_a_flight_with_one_stop_when_nobody_flies_direct():
    """The list of the cheapest flights to Nairobi had only those with two stops each way."""

    class Far(FakeEngine):
        async def flights(self, query, compare=True):
            found = await super().flights(query, compare)
            if query.max_stops is None:
                found.offers = [o for o in found.offers if len(o.outbound) > 2]
            return found

    engine = Far([flight(400, stops=2), flight(700, stops=1)], STAYS)
    found = await find_offers(engine, BRIEF, print)
    stops = {kind: len(pair.flight.outbound) - 1 for kind, pair in found.suggestions.items()}
    assert (stops["cheapest"], stops["comfortable"]) == (2, 1)
    assert {q.max_stops for q in engine.flight_queries} == {None, 0, 1}


async def test_cheapest_counts_the_sum_not_the_flight_alone():
    later = {"start": date(2027, 5, 9), "end": date(2027, 5, 16)}
    engine = FakeEngine([flight(300, **later), flight(400)], [stay(2000, 8, **later), stay(900, 8)])
    found = await find_offers(engine, BRIEF.model_copy(update={"flex_days": 1}), print)
    assert found.suggestions["cheapest"].total == 1300


async def test_same_hotel_from_many_searches_is_listed_once():
    found = await find_offers(FakeEngine(FLIGHTS, STAYS), BRIEF, print)
    assert len({s.name for s in found.stays}) == len(found.stays) == 3


async def test_own_transport_asks_only_about_stays():
    engine = FakeEngine([], STAYS)
    brief = TripBrief(
        transport="own", destination="Sopot", departure_date=START, return_date=END, adults=2
    )
    assert brief.missing() == []
    found = await find_offers(engine, brief, print)
    assert engine.flight_queries == []
    assert found.suggestions["cheapest"].flight is None


async def test_stays_are_asked_about_before_the_flights_are_known():
    class Slow(FakeEngine):
        asked_about_stays = asyncio.Event()

        async def flights(self, query, compare=True):
            await asyncio.wait_for(self.asked_about_stays.wait(), 1)
            return await super().flights(query, compare)

        async def stays(self, query, around=None):
            self.asked_about_stays.set()
            return await super().stays(query)

    engine = Slow(FLIGHTS, STAYS)
    assert (await find_offers(engine, BRIEF, print)).suggestions
    assert len(engine.stay_queries) == 3  # asked once, although needed twice


async def test_failed_stays_are_an_error_not_an_empty_answer():
    engine = FakeEngine(FLIGHTS, ProviderError("Trivago is down"))
    with pytest.raises(ProviderError, match="Trivago is down"):
        await find_offers(engine, BRIEF, print)


def test_one_pair_gives_one_variant():
    assert list(suggest(pair_up([flight(100)], [stay(100, 9)], BRIEF), BRIEF)) == ["cheapest"]


def test_note_keeps_old_answers_and_forgets_on_request():
    changed = BRIEF.updated(BriefChanges(adults=3, forget=["budget"]))
    assert (changed.adults, changed.budget, changed.destination) == (3, None, "Barcelona")


def test_note_refuses_dates_in_the_past():
    with pytest.raises(ValueError, match="past"):
        BRIEF.updated(BriefChanges(departure_date=date(2025, 5, 8))).check()
    with pytest.raises(ValueError, match="past"):
        TripBrief(return_date=date(2025, 5, 8)).check()


def test_cached_tokens_are_cheaper_and_long_questions_dearer():
    usage = {
        "input_tokens": 10_000,
        "output_tokens": 1_000,
        "total_tokens": 11_000,
        "input_token_details": {"cache_read": 8_000, "ephemeral_5m_input_tokens": 1_000},
    }
    haiku = "anthropic:claude-haiku-5-5"
    # 1000 * 0.10 + 8000 * 0.01 + 1000 * 0.125 + 1000 * 0.50, per million
    assert cost_usd(haiku, usage) == pytest.approx(Decimal("0.000805"))
    long = {"input_tokens": 200_000, "output_tokens": 0, "total_tokens": 200_000}
    assert cost_usd(haiku, long) == pytest.approx(Decimal("0.1"))


def config(**values) -> Settings:
    return Settings(_env_file=None, **({"ai_model": ""} | values))


def test_model_follows_the_key():
    assert choose_model(config()) == STAND_IN
    assert choose_model(config(google_api_key="x")) == "google_genai:gemini-3.5-flash-lite"
    both = config(google_api_key="x", anthropic_api_key="x")
    assert choose_model(both) == "anthropic:claude-haiku-5-5"
    with pytest.raises(ValueError, match="no price"):
        choose_model(config(ai_model="openai:something-new"))
    with pytest.raises(ValueError, match="needs an API key"):
        choose_model(config(ai_model="openai:gpt-6-luna"))


@pytest.mark.parametrize("provider", ["anthropic", "openai", "google"])
def test_every_provider_can_be_built(provider):
    settings = config(**{f"{provider}_api_key": "x"}, ai_effort="low")
    assert build_model(choose_model(settings), settings)


def test_openai_thinks_shortly_unless_told_otherwise():
    def effort(**values):
        settings = config(openai_api_key="x", **values)
        return build_model(choose_model(settings), settings).reasoning_effort

    assert (effort(), effort(ai_effort="high")) == ("low", "high")


@pytest.mark.parametrize(
    ("model", "chosen", "ai_effort", "expected"),
    [
        ("openai:gpt-6-luna", True, None, "medium"),
        ("openai:gpt-6-luna", False, None, None),
        ("openai:gpt-6-luna", True, "low", None),
        ("anthropic:claude-haiku-5-5", True, None, None),
    ],
)
async def test_plan_of_the_days_gets_more_thinking(model, chosen, ai_effort, expected):
    asked = []

    async def handler(request):
        asked.append(request.model_settings.get("reasoning_effort"))
        return ModelResponse(result=[])

    request = ModelRequest(model=None, messages=[], state={"messages": [], "chosen": chosen})
    guard = Guard(model, config(ai_effort=ai_effort))
    with pytest.raises(IndexError):  # There is no answer to count.
        await guard.awrap_model_call(request, handler)
    assert asked == [expected]


def test_stand_in_reads_a_simple_sentence():
    assert read_trip("Warszawa - Barcelona, 8.05.2027 - 15.05.2027, 2 osoby, 5 000 zł") == {
        "origins": ["Warszawa"],
        "destination": "Barcelona",
        "departure_date": "2027-05-08",
        "return_date": "2027-05-15",
        "adults": 2,
        "budget": 5000,
    }


def test_landing_after_midnight_still_needs_a_bed_that_night():
    late = flight(500)
    late.outbound[-1].arrival = datetime(2027, 5, 9, 0, 55)
    assert late.dates == (START, END)
    late.outbound[-1].arrival = datetime(2027, 5, 9, 7, 0)
    assert late.dates == (date(2027, 5, 9), END)


def test_budget_for_each_person_is_multiplied():
    each = BRIEF.model_copy(update={"budget_per_person": True, "children_ages": [5]})
    assert (BRIEF.total_budget(), each.total_budget()) == (5000, 15000)


def test_dawn_and_another_airport_lose_to_an_easy_flight():
    dawn, elsewhere, easy = flight(500, hour=6), flight(550), flight(800, hour=22)
    elsewhere.inbound[-1].to_airport = "WMI"  # `easy` lands at 23:00, which is still fine
    pairs = pair_up([dawn, elsewhere, easy], [stay(1000, 8.6, stars=4)], BRIEF)
    assert best_left("sensible", pairs, [], BRIEF).flight is easy
    assert best_left("comfortable", pairs, [], BRIEF).flight is easy


def test_comfortable_variant_shows_another_hotel():
    flights = [flight(400), flight(500)]
    pairs = pair_up(flights, [stay(1000, 5), stay(1500, 8.6, 4), stay(2500, 9.4, 0)], BRIEF)
    hotels = {kind: pair.stay.name for kind, pair in suggest(pairs, BRIEF).items()}
    assert hotels == {
        "cheapest": "Hotel 1000",
        "sensible": "Hotel 1500",
        "comfortable": "Hotel 2500",
    }


@pytest.mark.parametrize(
    ("name", "shared"),
    [
        ("Habitación en piso compartido", True),
        ("Purple Nest Hostel", True),
        ("Habitación Sol 2", True),
        ("Stanza in appartamento condiviso", True),
        ("Hostal Bisbal", False),  # a small Spanish hotel
        ("Hotel Dormero", False),
    ],
)
def test_shared_places_are_recognised(name, shared):
    offer = stay(1000, 9).model_copy(update={"name": name})
    assert is_shared(offer) is shared
    assert (
        not shared
        or suggest(pair_up([flight(1), flight(2)], [offer, stay(1200, 8.1)], BRIEF), BRIEF)[
            "sensible"
        ].stay.name
        == "Hotel 1200"
    )


def test_hostel_is_recognised_by_its_kind():
    assert is_shared(stay(1000, 9).model_copy(update={"stay_type": "hostel"}))


def test_dates_are_compared_by_prices_from_one_source():
    later = {"start": date(2027, 5, 9), "end": date(2027, 5, 16)}
    checked, other = flight(500), flight(620, **later)
    checked.provider = "google_flights"
    checked.other_prices = [
        PriceSource(provider="kiwi", seller="Kiwi.com", total_price=Decimal(600), url="x")
    ]
    offers = [checked, other, stay(1000, 8), stay(1000, 8, **later)]
    numbers = {str(o.id): f"N{i}" for i, o in enumerate(offers)}
    text = describe(Found(flights=offers[:2], stays=offers[2:]), numbers, BRIEF)
    assert "05-15: cheapest flight 600 + cheapest stay rated 8.0 or more 1000 = 1600 PLN" in text
    assert "05-16: cheapest flight 620 + cheapest stay rated 8.0 or more 1000 = 1620 PLN" in text


async def test_every_date_gets_good_stays():
    """The cheapest flight can come with a week when good hotels are dear."""
    later = {"start": date(2027, 5, 9), "end": date(2027, 5, 16)}
    stays = [stay(1000, 6), stay(2500, 8.4), stay(1100, 6, **later), stay(1300, 8.4, **later)]
    engine = FakeEngine([flight(400), flight(500, **later)], stays)
    found = await find_offers(engine, BRIEF.model_copy(update={"flex_days": 1}), print)
    totals = {kind: pair.total for kind, pair in found.suggestions.items()}
    assert (totals["cheapest"], totals["sensible"]) == (1400, 1800)


def test_comfortable_uses_the_budget_only_for_something_better():
    stays = [stay(1000, 6), stay(1500, 8.6, 4), stay(1600, 8.6, 4), stay(2600, 9.4, 4)]
    pairs = pair_up([flight(400), flight(500)], [*stays, stay(4400, 9.5, 4)], BRIEF)

    def comfortable(budget):
        return suggest(pairs, BRIEF.model_copy(update={"budget": budget}))[
            "comfortable"
        ].stay.total_price

    assert comfortable(5000) == 2600  # not 4400: a tenth of a point is not worth it
    assert comfortable(2300) == 1600  # the only one in the budget that is not on another card
    assert comfortable(1000) == 1600  # nothing fits, so the least over it


def test_card_says_what_the_extra_money_buys():
    late, easy = flight(400, stops=1, hour=5), flight(600)
    late.inbound[-1].to_airport = "WMI"
    hostel = stay(1000, 7.0, stars=0).model_copy(update={"name": "Sea Hostel"})
    hotel = stay(2000, 9.3, stars=4)
    hotel.conditions = ["Ze śniadaniem", "Bezpłatne anulowanie"]
    assert gains(Pair(easy, hotel), Pair(late, hostel)) == [
        "lot bez przesiadek",
        "wygodniejsze godziny lotu",
        "powrót na to samo lotnisko",
        "nocleg bez dzielenia go z obcymi",
        "ocena gości 9,3 zamiast 7",
        "4 gwiazdki",
        "śniadania w cenie",
        "bezpłatne anulowanie",
    ]
    assert gains(Pair(late, hostel), Pair(late, hostel)) == []
    in_town = stay(1500, 7).model_copy(update={"centre_m": 600})
    far = in_town.model_copy(update={"centre_m": 13100})
    assert gains(Pair(late, in_town), Pair(late, far)) == ["600 m do centrum zamiast 13,1 km"]


async def test_stay_close_to_a_beach_wins_when_the_user_wants_it():
    def at(east: float, offer: StayOffer) -> StayOffer:
        offer.latitude, offer.longitude = 41.0, 2.0 + east
        return offer

    class Coast(FakeEngine):
        async def beaches(self, destination):
            if destination != "Barcelona":
                raise ProviderError("Nie udało się sprawdzić odległości od plaży")
            return [(41.0, 2.0)]

    # A hundredth of a degree is about 840 m here.
    stays = [at(0.001, stay(1000, 5)), at(0.05, stay(1500, 8.6)), at(0.002, stay(1900, 8.6))]
    engine = Coast([flight(400), flight(500)], stays)
    found = await find_offers(engine, BRIEF, print)
    assert found.suggestions["sensible"].stay.name == "Hotel 1500"
    by_the_sea = BRIEF.model_copy(update={"near": ["beach"]})
    best = (await find_offers(engine, by_the_sea, print)).suggestions["sensible"].stay
    assert (best.name, best.beach_m) == ("Hotel 1900", 168)
    assert engine.around == (41.0, 2.0)
    unknown = await find_offers(
        engine, by_the_sea.model_copy(update={"destination": "Sitges"}), print
    )
    assert unknown.warnings == ["Nie udało się sprawdzić odległości od plaży"]
    assert unknown.suggestions["sensible"].stay.name == "Hotel 1500"


async def test_beaches_come_from_the_second_server_and_are_remembered():
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.host)
        if len(asked) == 1:
            return httpx.Response(504)
        way = {"type": "way", "geometry": [{"lat": 1.0, "lon": 2.0}, {"lat": 1.0, "lon": 2.1}]}
        group = {"type": "relation", "members": [way, {"type": "node"}]}
        node = {"type": "node", "lat": 1.5, "lon": 2.5}
        return httpx.Response(200, json={"elements": [way, group, node]})

    beaches = Beaches(httpx.AsyncClient(transport=httpx.MockTransport(answer)), pause=0)
    place = Place("Anywhere", latitude=1.0, longitude=2.0)
    found = await beaches.around(place)
    assert await beaches.around(place) == found == [(1.0, 2.0), (1.0, 2.1)] * 2 + [(1.5, 2.5)]
    assert len(set(asked)) == len(asked) == 2
    assert nearest((1.0, 2.001), found) == 111
    assert nearest((1.0, 2.0), []) is None


def day(first: int, nights: int = 7) -> dict[str, date]:
    return {"start": date(2027, 5, first), "end": date(2027, 5, first + nights)}


FLEXIBLE = BRIEF.model_copy(update={"flex_days": 5})


async def test_easier_flight_on_other_dates_gets_its_own_stays():
    """The three cheapest dates had only two stops, so nobody saw the flight a day later."""
    cheap = [flight(400 + n, stops=2, **day(4 + n)) for n in range(3)]
    easy = flight(600, stops=1, **day(10))
    hotels = [stay(1500 + n, 8.6, **day(first)) for n, first in enumerate((4, 5, 6, 10))]
    found = await find_offers(FakeEngine([*cheap, easy], hotels), FLEXIBLE, print)
    assert found.suggestions["cheapest"].flight.total_price == 400
    assert found.suggestions["comfortable"].flight.total_price == 600
    assert found.notable["with at most one stop"].total_price == 600
    numbers = {str(o.id): f"X{i}" for i, o in enumerate([*found.flights, *found.stays])}
    assert "with at most one stop, 200 PLN more" in describe(found, numbers, FLEXIBLE)


async def test_easy_flight_above_the_budget_is_not_worth_a_search():
    cheap = [flight(400 + n, stops=2, **day(4 + n)) for n in range(3)]
    engine = FakeEngine([*cheap, flight(6000, **day(10))], [stay(1500, 8.6, **day(4))])
    found = await find_offers(engine, FLEXIBLE, print)
    assert date(2027, 5, 10) not in {q.check_in for q in engine.stay_queries}
    assert found.notable == {}


async def test_flight_from_the_city_named_first_is_always_compared():
    def from_gdansk(offer: FlightOffer) -> FlightOffer:
        offer.outbound[0].from_airport = offer.inbound[-1].to_airport = "GDN"
        return offer

    class TwoCities(FakeEngine):
        async def flights(self, query, compare=True):
            found = await super().flights(query, compare)
            home = query.origins == ["Gdańsk"]
            found.offers = [
                o for o in found.offers if (o.outbound[0].from_airport == "GDN") == home
            ]
            return found

    home = from_gdansk(flight(700, **day(10)))
    hotels = [stay(1500, 8.6, **day(first)) for first in (4, 5, 6, 10)]
    engine = TwoCities([*(flight(400 + n, **day(4 + n)) for n in range(3)), home], hotels)
    brief = FLEXIBLE.model_copy(update={"origins": ["Gdańsk", "Warszawa"]})
    found = await find_offers(engine, brief, print)
    assert found.notable["from Gdańsk"].total_price == 700
    assert 700 in [f.total_price for f in found.flights]


def test_card_warns_about_what_hurts_later():
    fine = Pair(flight(500), stay(1500, 8.6))
    assert cautions(fine) == []
    early = flight(400, hour=5)
    few = stay(900, 9.5).model_copy(update={"reviews": 37})
    assert cautions(Pair(early, few)) == [
        "wylot już o 05:00",
        "powrót o 05:00, na lotnisku trzeba być 2 h wcześniej",
        "mało opinii: 37",
    ]
    unknown = few.model_copy(update={"rating": None, "name": "Hostel Sol"})
    assert cautions(Pair(None, unknown)) == [
        "hostel albo wspólne mieszkanie",
        "nocleg bez ocen gości",
    ]


def test_price_of_one_bed_is_not_taken_for_the_group():
    dorm = stay(365, 8.7).model_copy(update={"stay_type": "hostel"})
    assert "bardzo niska cena, sprawdź, czy nie jest za jedno łóżko" in cautions(
        Pair(None, dorm), 4
    )
    assert cautions(Pair(None, dorm)) == ["hostel albo wspólne mieszkanie"]


def test_one_more_star_is_not_worth_a_third_of_the_budget():
    cheap = [Pair(flight(500), stay(price, 8.0)) for price in (1000, 1100)]
    flat = Pair(flight(500), stay(4500, 9.5, stars=0))
    hotel = Pair(flight(500), stay(8000, 9.4, stars=4))
    brief = BRIEF.model_copy(update={"budget": 10_000})
    assert suggest([*cheap, flat, hotel], brief)["comfortable"] is flat
    near = Pair(flight(500), stay(4800, 9.4, stars=4))
    assert suggest([*cheap, flat, near], brief)["comfortable"] is near


def test_saving_on_other_dates_is_counted_by_code():
    shorter = flight(306, **day(9, 6))
    assert _nearby_line(shorter, [flight(400), flight(500)]).startswith(
        "SAVES 94 PLN, but 6 nights instead of 7 | 2027-05-09 to 2027-05-15"
    )
    assert _nearby_line(flight(450), [flight(400)]).startswith("50 PLN MORE, but not tiring")


def test_the_same_hotel_comes_back_only_with_a_better_flight():
    hotel = stay(1500, 8.6, stars=4)
    dawn, morning = Pair(flight(400, hour=4), hotel), Pair(flight(600), hotel)
    later = Pair(flight(650, hour=10), hotel)
    assert list(suggest([dawn, morning, later], BRIEF)) == ["cheapest", "sensible"]
    assert suggest([morning, later], BRIEF).keys() == {"cheapest"}
    assert gains(morning, dawn) == ["wygodniejsze godziny lotu"]
    fewer = Pair(flight(700, stops=1), hotel), Pair(flight(500, stops=2), hotel)
    assert gains(*fewer)[0] == "mniej przesiadek w jedną stronę: 1 zamiast 2"


def test_small_budget_does_not_push_a_dear_hotel():
    """In Stockholm the cheapest pair fitted 1300 PLN, and code allowed nothing below 2943 as the
    sensible one, so the user saw a card for 1261 and another for 3672."""
    brief = BRIEF.model_copy(update={"budget": 1300})
    dawn, day = flight(280, hour=5), flight(504)
    cheap, flat, hotel = stay(981, 8.6), stay(1030, 9.5), stay(2439, 8.6)
    flat.name, hotel.name, flat.reviews = "Studio", "Hotel", 37
    pairs = pair_up([dawn, day], [cheap, flat, hotel], brief)
    chosen = suggest(pairs, brief)
    assert chosen["cheapest"].total == 1261
    assert chosen["sensible"].stay is flat and chosen["sensible"].total == 1310

    def check(pair: Pair, best: Pair) -> None:
        _check_standard("sensible", pair, best, {"F": day, "S": hotel}, brief)

    check(Pair(dawn, flat), Pair(day, hotel))
    # A bad stay far over the budget is still refused.
    with pytest.raises(ValueError, match="is better"):
        check(Pair(day, stay(1500, 5)), Pair(day, hotel))


def test_change_between_two_airlines_is_at_their_own_risk():
    """Ryanair to Milan and Wizz Air home looked like one ticket."""

    def warned(first: str, second: str, provider: str = "google_flights") -> list[str]:
        way = flight(500, stops=1)
        way.provider, way.inbound = provider, []
        way.outbound[0].carrier, way.outbound[1].carrier = first, second
        return cautions(Pair(way, stay(1000, 8.5)))

    risky = "MUC: przesiadka na własne ryzyko, Ryanair i Wizz Air to osobne bilety"
    assert warned("Ryanair", "Wizz Air") == [risky]
    # Airlines that work together sell one ticket, and Kiwi also joins those that do not.
    assert warned("LOT", "Lufthansa") == warned("LOT", "LOT", "kiwi") == []
    unsure = "MUC: przesiadka {}, sprawdź, czy to jeden bilet"
    assert warned("LOT", "Lufthansa", "kiwi") == [unsure.format("LOT i Lufthansa")]
    assert warned("Ryanair", "Ryanair") == [unsure.format("Ryanair")]
    # Two companies of one group are not two strangers.
    assert warned("Wizz Air", "Wizz Air Malta") == [unsure.format("Wizz Air i Wizz Air Malta")]
    assert warned("Ryanair", "Buzz") == [unsure.format("Ryanair i Buzz")]


def test_very_cheap_stay_is_worth_a_look():
    """A flat in Tirana for 195 PLN, four nights and two people, had no word about it."""
    pair = Pair(None, stay(500, 8.6))
    text = "bardzo niska cena noclegu, sprawdź, czy jest za wszystkich i za cały pobyt"
    assert cautions(pair, people=2) == [text]
    assert cautions(pair, people=1) == []
