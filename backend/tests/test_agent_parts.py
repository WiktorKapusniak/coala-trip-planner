"""The parts of the agent that need neither a model nor a database."""

import asyncio
import uuid
from datetime import date, datetime
from decimal import Decimal

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse

from app.agent.costs import STAND_IN, cost_usd
from app.agent.finder import Found, best_left, find_offers, is_shared, pair_up, suggest
from app.agent.guard import Guard
from app.agent.model import build_model, choose_model
from app.agent.stand_in import read_trip
from app.agent.state import BriefChanges, TripBrief
from app.agent.tools import describe
from app.config import Settings
from app.search.providers.base import PlaceError, ProviderError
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

    async def stays(self, query) -> StayResults:
        self.stay_queries.append(query)
        if isinstance(self.hotels, Exception):
            raise self.hotels
        fits = [
            h
            for h in self.hotels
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
    assert len(steps) == 3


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

        async def stays(self, query):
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
    assert list(suggest(pair_up([flight(100)], [stay(100, 9)], BRIEF))) == ["cheapest"]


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
    assert best_left("sensible", pairs, []).flight is easy
    assert best_left("comfortable", pairs, []).flight is easy


def test_comfortable_variant_shows_another_hotel():
    flights = [flight(400), flight(500)]
    pairs = pair_up(flights, [stay(1000, 5), stay(1500, 8.6, 4), stay(2500, 9.4, 0)], BRIEF)
    hotels = {kind: pair.stay.name for kind, pair in suggest(pairs).items()}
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
        or suggest(pair_up([flight(1), flight(2)], [offer, stay(1200, 8.1)], BRIEF))[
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
    assert "2027-05-08 to 2027-05-15: 600 PLN; 2027-05-09 to 2027-05-16: 620 PLN" in text
