"""Looking for a destination: rough prices, rejected places and the choice."""

from decimal import Decimal

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.agent.explorer import Area, explore
from app.agent.plan_tools import was_named
from app.agent.state import BriefChanges, Rejected
from app.search.places import PlaceResolver
from app.search.providers.base import PlaceError, ProviderError
from app.search.providers.kiwi import KiwiFlights
from app.search.schemas import CityFlight, FlightQuery
from tests.conftest import WARSAW, FakeTool, load
from tests.test_agent_parts import BRIEF, FLIGHTS, STAYS, FakeEngine, flight
from tests.test_chat import Script, call, talk  # noqa: F401
from tests.test_engine import FLIGHT, engine
from tests.test_places import town

TRIP = BRIEF.model_copy(update={"destination": None})
CITIES = {
    "Sicily": [("Katania", "Włochy", 900), ("Palermo", "Włochy", 950)],
    "Crete": [("Chania", "Grecja", 1400)],
    "Europe": [("Oslo", "Norwegia", 500), ("Stuttgart", "Niemcy", 550), ("Katania", "Włochy", 900)],
}


class Explorer(FakeEngine):
    """Knows a few cities. Every stay costs the same, so the flight decides."""

    async def explore(self, query, country):
        if query.destination not in CITIES:
            raise ProviderError("Kiwi: down")
        return [
            CityFlight(city=city, country=land, flight=flight(price))
            for city, land, price in CITIES[query.destination]
        ]

    async def polish_name(self, city, country):
        if city == "Oslo":
            raise PlaceError("unknown")
        return f"{city}, {country}"


def areas(*names: str) -> list[Area]:
    return [Area(name=n) for n in names]


async def names(trip, *where: str) -> list[str]:
    ideas, _ = await explore(Explorer(FLIGHTS, STAYS), trip, areas(*where), lambda _: None)
    return [i.name.split(",")[0] for i in ideas]


async def test_cities_from_all_areas_are_priced_and_sorted():
    ideas, missing = await explore(
        Explorer(FLIGHTS, STAYS), TRIP, areas("Sicily", "Crete", "Atlantis"), lambda _: None
    )
    assert missing == {"Atlantis": "the source did not answer"}
    assert [(i.name, i.total_price) for i in ideas] == [
        ("Katania, Włochy", 2400),
        ("Palermo, Włochy", 2450),
        ("Chania, Grecja", 2900),
    ]
    assert (ideas[0].stay_price, ideas[0].stops, ideas[0].from_airport) == (1500, 0, "WAW")
    with pytest.raises(ProviderError):
        await names(TRIP, "Atlantis")


async def test_place_without_a_price_is_named():
    class NoHotels(Explorer):
        async def stays(self, query, around=None):
            found = await super().stays(query, around)
            if query.destination.startswith("Chania"):
                found.offers = []
            return found

        async def explore(self, query, country):
            return [] if query.destination == "Malta" else await super().explore(query, country)

    trip = TRIP.updated(BriefChanges(reject=[Rejected(place="Włochy")]))
    engine = NoHotels(FLIGHTS, STAYS)
    where = areas("Sicily", "Crete", "Malta", "Europe")
    ideas, missing = await explore(engine, trip, where, lambda _: None)
    assert [i.name for i in ideas] == ["Stuttgart, Niemcy"]
    assert missing == {
        "Sicily": "turned down before or not known as a city",
        "Crete": "no well rated stay with a price on these dates",
        "Malta": "no flights on these dates, or the source does not know such an area",
    }


async def test_rejected_places_do_not_come_back():
    assert await names(TRIP, "Europe") == ["Stuttgart", "Katania"]
    changed = TRIP.updated(BriefChanges(reject=[Rejected(place="stuttgart", why="nudno")]))
    assert await names(changed, "Europe") == ["Katania"]
    changed = changed.updated(BriefChanges(reject=[Rejected(place="Włochy")]))
    assert await names(changed, "Europe", "Sicily", "Crete") == ["Chania"]


def test_rejecting_the_chosen_city_and_changing_ones_mind():
    note = BRIEF.updated(BriefChanges(reject=[Rejected(place="Barcelona")]))
    assert note.destination is None
    note = note.updated(BriefChanges(destination="Barcelona"))
    assert (note.destination, note.rejected) == ("Barcelona", [])
    twice = BRIEF.updated(BriefChanges(reject=[Rejected(place="Majorka")]))
    assert len(twice.updated(BriefChanges(reject=[Rejected(place="majorka")])).rejected) == 1


async def test_ideas_become_a_list_and_the_button_starts_the_search(talk):  # noqa: F811
    look = {"when": {"first_day": "2027-05-08", "last_day": "2027-05-15"}, "nights": 7}
    where = [{"name": "Sicily", "country": "Italy"}, {"name": "Crete", "country": "Greece"}]
    note = {"origins": ["Warszawa"], "adults": 2, "budget": 2500}
    model = Script(
        lines=[
            call("update_trip_brief", changes=note),
            call("check_destinations", treat=None, areas=where),
            call("check_destinations", treat=None, areas=where, **look),
            call("show_destinations", picks=[{"number": "D9", "why": "x"}]),
            call(
                "show_destinations",
                picks=[{"number": "D1", "why": "Etna"}, {"number": "D3", "why": "Plaże"}],
            ),
            AIMessage("Co wybierasz?"),
            call("search_offers"),
            AIMessage("Szukam"),
        ]
    )
    chat = talk(model, monthly_limit_per_user_usd=100, monthly_limit_usd=100)
    chat.service._engine = Explorer(FLIGHTS, STAYS)
    view = (await chat.say("gdzieś, gdzie ciepło, w maju"))[-1]["view"]
    answers = [m.text for m in model.seen[-1] if isinstance(m, ToolMessage)]
    assert "when or nights" in answers[1]
    assert "D1 | Katania, Włochy | 2027-05-08 to 2027-05-15 | flight 900 PLN" in answers[2]
    assert "no D9" in answers[3]
    [shown] = [e["ideas"] for e in view["entries"] if e["role"] == "ideas"]
    assert [(c["name"], Decimal(c["total_price"]), c["over_budget"]) for c in shown["cards"]] == [
        ("Katania, Włochy", 2400, False),
        ("Chania, Grecja", 2900, True),
    ]
    assert view["brief"]["destination"] is None
    view = (await chat.say("Wybieram", destination="Katania, Włochy"))[-1]["view"]
    assert "nothing is missing. Call search_offers" in model.seen[-2][-1].text
    assert view["brief"]["destination"] == "Katania, Włochy"
    assert view["brief"]["departure_date"] == "2027-05-08"
    assert "== 2027-05-08 to 2027-05-15 ==" in model.seen[-1][-1].text


async def test_places_already_on_cards_are_marked(talk):  # noqa: F811
    look = {"when": {"first_day": "2027-05-08", "last_day": "2027-05-15"}, "nights": 7}
    where = [{"name": "Sicily", "country": "Italy"}, {"name": "Crete", "country": "Greece"}]
    model = Script(
        lines=[
            call("update_trip_brief", changes={"origins": ["Warszawa"], "adults": 2}),
            call("check_destinations", treat=None, areas=where, **look),
            call("show_destinations", picks=[{"number": "D1", "why": "Etna"}]),
            AIMessage("Co wybierasz?"),
            call("update_trip_brief", changes={"style": "plaża"}),
            call("check_destinations", treat=None, areas=where, **look),
            AIMessage("Szukam"),
        ]
    )
    chat = talk(model, monthly_limit_per_user_usd=100, monthly_limit_usd=100)
    chat.service._engine = Explorer(FLIGHTS, STAYS)
    await chat.say("gdzieś, gdzie ciepło, w maju")
    await chat.say("coś jeszcze?")
    first, _, _, note, again = [m.text for m in model.seen[-1] if isinstance(m, ToolMessage)]
    assert "Already shown" not in first
    assert "Already shown, leave out of new ideas: Katania, Włochy." in note
    marked = [line.split(" | ")[1] for line in again.splitlines() if "ALREADY SHOWN" in line]
    assert marked == ["Katania, Włochy"]


async def test_changed_airport_prices_the_shown_places_again(talk):  # noqa: F811
    class FromTwoCities(Explorer):
        async def explore(self, query, country):
            found = await super().explore(
                query.model_copy(update={"destination": "Sicily"}), country
            )
            if "Kraków" in query.origins:
                found[0] = found[0].model_copy(update={"flight": flight(400)})
            return [c for c in found if query.destination in ("Sicily", c.city)]

    look = {"when": {"first_day": "2027-05-08", "last_day": "2027-05-15"}, "nights": 7}
    picks = [{"number": "D1", "why": "Etna"}, {"number": "D2", "why": "Targi"}]
    model = Script(
        lines=[
            call("update_trip_brief", changes={"origins": ["Warszawa"], "adults": 2}),
            call("check_destinations", treat=None, areas=[{"name": "Sicily"}], **look),
            call("show_destinations", picks=picks),
            AIMessage("Co wybierasz?"),
            call("update_trip_brief", changes={"origins": ["Warszawa", "Kraków"]}),
            call("show_destinations", picks=picks),
            call("recheck_destinations"),
            call("show_destinations", picks=[{"number": "D3", "why": "Etna"}]),
            call("recheck_destinations"),
            AIMessage("Katania potaniała"),
        ]
    )
    chat = talk(model, monthly_limit_per_user_usd=100, monthly_limit_usd=100)
    chat.service._engine = FromTwoCities(FLIGHTS, STAYS)
    await chat.say("gdzieś, gdzie ciepło, w maju")
    view = (await chat.say("mogę też z Krakowa"))[-1]["view"]
    note, refused, again, _, nothing = [
        m.text for m in model.seen[-1] if isinstance(m, ToolMessage)
    ][3:]
    assert "Call recheck_destinations before" in note
    assert "D1, D2 have prices for the old note" in refused
    first, second = again.splitlines()[1:3]
    assert first.startswith("D3 | Katania, Włochy") and first.endswith("CHEAPER by 500 PLN")
    assert second.startswith("D4 | Palermo, Włochy") and second.endswith("price as before")
    # Palermo was checked and left out by the model, so nothing on the screen has an old price.
    assert "Nothing to price again" in nothing
    [card] = [e["ideas"] for e in view["entries"] if e["role"] == "ideas"][-1]["cards"]
    assert (Decimal(card["old_price"]), Decimal(card["total_price"])) == (2400, 1900)


async def test_kiwi_is_asked_for_one_easy_flight_to_each_city():
    answer = load("kiwi_warsaw_barcelona.json")
    tool = FakeTool({"itineraries": []}, answer)
    query = FlightQuery.model_construct(**(FLIGHT.model_dump() | {"destination": "Spain"}))
    found = await KiwiFlights(tool).explore(query, WARSAW, "Spain")
    assert (found[0].city, found[0].country, found[0].from_country) == (
        "Barcelona",
        "Spain",
        "Poland",
    )
    first, second = tool.calls
    assert (first["flyTo"], first["one_for_city"], first["max_sector_stopovers"]) == (
        "Spain",
        True,
        1,
    )
    assert "max_sector_stopovers" not in second


async def test_places_in_another_country_are_dropped():
    answer = load("kiwi_warsaw_barcelona.json")
    query = FlightQuery.model_construct(**(FLIGHT.model_dump() | {"destination": "Sopot"}))
    assert await engine(FakeTool(answer)).explore(query, "Poland") == []
    [found] = await engine(FakeTool(answer)).explore(query, "Spain")
    assert found.flight.total_price == min(Decimal(str(i["price"])) for i in answer["itineraries"])


async def test_polish_name_resolves_to_the_same_city():
    here = {"latitude": 39.57, "longitude": 2.65}
    polish = town(1, "Palma de Mallorca", "Hiszpania", 438_000, "PPLA") | here
    english = town(1, "Palma", "Spain", 438_000, "PPLA") | here
    mexican = town(2, "Palma de Mallorca", "Mexico", 100, "PPL") | here

    def reply(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("search"):
            return httpx.Response(200, json={"results": [mexican, english]})
        return httpx.Response(200, json=polish if "pl" in str(request.url.query) else english)

    places = PlaceResolver(httpx.AsyncClient(transport=httpx.MockTransport(reply)))
    label = await places.polish_name("Palma, Majorca", "Spain")
    assert label == "Palma de Mallorca, Hiszpania"
    place = await places.resolve(label)
    assert (place.name, place.country) == ("Palma, Majorca", "Spain")


async def test_place_chosen_in_words_takes_its_dates_from_the_card(talk):  # noqa: F811
    look = {"when": {"first_day": "2027-05-08", "last_day": "2027-05-15"}, "nights": 7}
    model = Script(
        lines=[
            call("update_trip_brief", changes={"origins": ["Warszawa"], "adults": 2}),
            call(
                "check_destinations",
                treat={"name": "Crete", "country": "Greece"},
                areas=[{"name": "Sicily", "country": "Italy"}],
                **look,
            ),
            call("show_destinations", picks=[{"number": "D1", "why": "Etna"}]),
            AIMessage("Co wybierasz?"),
            call("update_trip_brief", changes={"destination": "Katania"}),
            AIMessage("Szukam"),
        ]
    )
    chat = talk(model, monthly_limit_per_user_usd=100, monthly_limit_usd=100)
    chat.service._engine = Explorer(FLIGHTS, STAYS)
    await chat.say("gdzieś, gdzie ciepło, w maju")
    assert "Crete is the treat: show it too" in model.seen[2][-1].text
    brief = (await chat.say("niech będzie Katania"))[-1]["view"]["brief"]
    assert brief["destination"] == "Katania, Włochy"
    assert (brief["departure_date"], brief["return_date"]) == ("2027-05-08", "2027-05-15")
    assert "The dates come from the card" in model.seen[-1][-1].text


async def test_model_does_not_choose_a_place_for_the_user(talk):  # noqa: F811
    """It once wrote Vilnius in the note right after the cards, before anybody answered."""
    look = {"when": {"first_day": "2027-05-08", "last_day": "2027-05-15"}, "nights": 7}
    model = Script(
        lines=[
            call("update_trip_brief", changes={"origins": ["Warszawa"], "adults": 2}),
            call("check_destinations", treat=None, areas=[{"name": "Sicily"}], **look),
            call("show_destinations", picks=[{"number": "D1", "why": "Etna"}]),
            call("update_trip_brief", changes={"destination": "Katania", "budget": 4000}),
            AIMessage("Co wybierasz?"),
        ]
    )
    chat = talk(model, monthly_limit_per_user_usd=100, monthly_limit_usd=100)
    chat.service._engine = Explorer(FLIGHTS, STAYS)
    view = (await chat.say("gdzieś, gdzie ciepło, w maju"))[-1]["view"]
    assert (view["brief"]["destination"], view["brief"]["budget"]) == (None, 4000)
    assert "has not chosen a place" in model.seen[-1][-1].text


async def test_town_picked_for_a_region_brings_up_routes(talk):  # noqa: F811
    async def told(words: str) -> str:
        model = Script(
            lines=[
                call("update_trip_brief", changes={"destination": "Barcelona"}),
                AIMessage("Skąd lecicie?"),
            ]
        )
        await talk(model, monthly_limit_per_user_usd=100, monthly_limit_usd=100).say(words)
        return model.seen[-1][-1].text

    assert "call propose_routes now" in await told("Katalonia, małe miasteczka")
    assert "propose_routes" not in await told("do Barcelony w maju")


@pytest.mark.parametrize(
    ("city", "said", "named"),
    [
        ("Malaga, Hiszpania", "Andaluzja, małe miasteczka", False),
        ("Malaga, Hiszpania", "lecimy do Malagi", True),
        ("Bari, Włochy", "bardzo tanio na południe Włoch", False),
        ("Bari, Włochy", "tydzień w Bari", True),
        ("Praga, Czechy", "weekend w Pradze", True),
        ("Wiedeń, Austria", "do Wiednia pociągiem", True),
        ("Madryt, Hiszpania", "w Madrycie", True),
        ("Kopenhaga, Dania", "coś w Kopenhadze", True),
        ("Kos, Grecja", "ile to kosztuje", False),
        ("Kos, Grecja", "wyspa Kos", True),
        ("Nowy Jork, USA", "do Nowego Jorku", True),
    ],
)
def test_name_of_a_town_is_known_in_every_form(city, said, named):
    message = HumanMessage(content=[{"type": "text", "text": said}])
    assert was_named(city, [message]) is named


async def test_card_of_a_place_warns_about_a_suspiciously_cheap_stay():
    """The cards with ideas were silent about what the cards with variants warn about."""

    class Cheap(Explorer):
        async def explore(self, query, country):
            return (await super().explore(query, country))[:1]

    cheap = [s.model_copy(update={"total_price": Decimal(100)}) for s in STAYS]
    [card], _ = await explore(Cheap(FLIGHTS, cheap), TRIP, areas("Sicily"), lambda _: None)
    [usual], _ = await explore(Cheap(FLIGHTS, STAYS), TRIP, areas("Sicily"), lambda _: None)
    assert any("bardzo niska cena noclegu" in c for c in card.cautions)
    assert not any("niska cena" in c for c in usual.cautions)
