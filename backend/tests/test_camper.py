"""A trip in a camper: campsites in place of hotels, the hire, the cards, the plan and the PDF."""

from datetime import date
from decimal import Decimal

import httpx
import pytest
from langchain_core.messages import AIMessage, ToolMessage

from app.agent.compare import cautions, gains
from app.agent.explorer import explore
from app.agent.finder import Pair, best_for, find_offers, suggest
from app.agent.road import HIGH_SEASON, LOW_SEASON, road_query, usual_hire
from app.agent.route_finder import find_route_offers
from app.agent.route_plan import ride_item
from app.agent.savings import find_savings
from app.agent.state import BriefChanges, Camper, TripBrief, searched_part
from app.agent.tools import _check_standard
from app.search.places import Place
from app.search.providers.base import ProviderError
from app.search.providers.campsites import Campsites, _is_named_stopover
from app.search.providers.openvan import OpenVan
from app.search.schemas import RideOffer, StayOffer, StayQuery, StayResults
from tests.test_agent_parts import END, START, FakeEngine, stay
from tests.test_chat import Script, call, talk  # noqa: F401
from tests.test_ideas import areas
from tests.test_pdf import links, read
from tests.test_roads import LOOP, PLACES, FakeRates, plan_days, with_roads

TRIP = TripBrief(
    transport="camper",
    origins=["Warszawa"],
    destination="Wiedeń",
    departure_date=START,
    return_date=END,
    adults=2,
)
VENICE = Place("Venice", "Italy", 45.44, 12.34)
SPLIT = Place("Split", "Croatia", 43.51, 16.44)
WEEK = StayQuery(destination="Wenecja", check_in=START, check_out=END, camping=True)
HIRE = 8 * LOW_SEASON
IN_SPLIT = round(7 * 73 * Decimal("0.47") * 4)


def in_guide(name: str, km: float, season: str = "abierto", price: str = "") -> dict:
    return {
        "nombre": name,
        "distancia_km": km,
        "temporada": season,
        "servicio_autocaravana": True,
        "admite_perros": name == "Miramare",
        "precio_desde": price,
        "lat": 45.44,
        "lng": 12.34 + km / 78,
        "url": f"https://guide.example/{name}",
    }


class Guide:
    def __init__(self, *sites: dict) -> None:
        self.sites, self.asked = list(sites), []

    async def __call__(self, tool: str, question: dict) -> dict:
        assert tool == "campings_cerca"
        self.asked.append(question)
        return {"campings": self.sites}


def on_map(number: int, lat: float, **tags: str) -> dict:
    return {
        "type": "node",
        "id": number,
        "lat": lat,
        "lon": 16.44,
        "tags": {"tourism": "camp_site"} | tags,
    }


def campsites(guide: Guide | None = None, *elements: dict, status: int = 200) -> Campsites:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"elements": list(elements)})

    client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    return Campsites(client, FakeRates(), guide, pause=0)


async def test_open_and_near_campsites_come_first_with_the_price_of_the_country():
    guide = Guide(
        in_guide("Unknown", 1, "desconocido"),
        in_guide("Miramare", 6.5, price="Desde 29,50 €/noche"),
        in_guide("Near", 3),
    )
    found = await campsites(guide).search(WEEK, VENICE)
    assert [site.name for site in found] == ["Near", "Miramare", "Unknown"]
    # 63 EUR for a night in Italy, 38% less in May.
    assert {site.total_price for site in found} == {round(7 * 63 * Decimal("0.62") * 4)}
    assert all(site.price_estimated and site.stay_type == "campsite" for site in found)
    assert found[1].conditions == ["Otwarty w tym terminie", "Ceny od 29,50 € za noc"]
    assert "Można z psem" in found[1].amenities
    assert found[2].conditions == ["Zapytaj, czy wtedy działa"]
    assert guide.asked[0]["fecha"] == str(START) and guide.asked[0]["autocaravana"] is True


async def test_map_knows_the_other_countries():
    guide = Guide(in_guide("Wrong", 1))
    source = campsites(
        guide,
        on_map(1, 43.60, name="Far", website="javascript:alert(1)", stars="4"),
        on_map(2, 43.52, name="Near", website="https://near.example", power_supply="yes"),
        on_map(3, 43.51, name="Tents only", caravans="no"),
        on_map(4, 43.51, name="Scouts", group_only="yes"),
    )
    near, far = await source.search(WEEK, SPLIT)
    assert guide.asked == []
    assert (near.name, near.url, near.amenities) == ("Near", "https://near.example", ["Prąd"])
    # Anybody can write an address on the map.
    assert (far.url, far.stars) == ("https://www.openstreetmap.org/node/1", 4)
    # In Croatia 53% less in May, with four stars as well: nobody gives an average for them.
    assert near.total_price == far.total_price == IN_SPLIT


async def test_price_follows_the_season_the_stars_and_the_kind():
    source = campsites(
        None,
        on_map(1, 43.52, name="Plain"),
        on_map(2, 43.53, name="Best", stars="5"),
        on_map(3, 43.54, name="Lot", tourism="caravan_site"),
        on_map(4, 43.55, name="Stellplatz am Meer"),
    )
    june = WEEK.model_copy(update={"check_in": date(2027, 6, 29), "check_out": date(2027, 7, 2)})
    plain, best, lot, named = await source.search(june, SPLIT)
    # Two nights in June and one in July.
    assert plain.total_price == round((73 + 2 * 73 * Decimal("0.47")) * 4)
    assert best.total_price == round((95 + 2 * 95 * Decimal("0.47")) * 4)
    assert abs(lot.total_price * 2 - plain.total_price) <= 1
    assert [site.stopover for site in (plain, best, lot, named)] == [False, False, True, True]

    # The lowest price of the year keeps the estimate from being lower still.
    guide = Guide(in_guide("Dear", 1, price="Desde 50 €/noche"))
    [dear] = await campsites(guide).search(WEEK, VENICE)
    assert dear.total_price == 7 * 50 * 4


def test_camper_gets_variants_by_the_kind_of_the_campsite():
    def site(price, **more):
        return stay(price, 0).model_copy(
            update={"stay_type": "campsite", "rating": None, "stars": None} | more
        )

    lot, plain, starred = site(300, stopover=True), site(600), site(700, stars=4)
    pairs = [Pair(None, s) for s in (lot, plain, starred)]
    chosen = suggest(pairs, TRIP)
    assert [pair.stay for pair in chosen.values()] == [lot, plain, starred]
    assert gains(chosen["sensible"], chosen["cheapest"]) == ["kemping z zapleczem zamiast postoju"]
    assert list(suggest([Pair(None, plain)], TRIP)) == ["cheapest"]


@pytest.mark.parametrize(
    ("name", "stopover"),
    [
        ("Camping Aire Libre", False),
        ("Camping- und Wohnmobilpark Seeblick", False),
        ("Aire de camping-car de Nice", True),
        ("Aire de services", True),
        ("Wohnmobilstellplatz am Hafen", True),
        ("Area sosta camper Venezia", True),
        ("Área de autocaravanas", True),
        ("El aire de la montaña", False),
    ],
)
def test_stopover_is_told_by_its_name(name, stopover):
    assert _is_named_stopover(name) is stopover


def test_better_camper_cards_are_not_stopovers():
    """The model may leave the stays out, and then the code took the second cheapest ones."""

    def site(price, **more):
        return stay(price, 0).model_copy(
            update={"stay_type": "campsite", "rating": None, "stars": None} | more
        )

    cheap, next_one, full = (
        Pair(None, s) for s in (site(300, stopover=True), site(320, stopover=True), site(600))
    )
    best = best_for("sensible", [cheap, next_one, full], [cheap], TRIP)
    assert best is full
    offers = {"S1": next_one.stay, "S2": full.stay}
    with pytest.raises(ValueError, match="showers"):
        _check_standard("sensible", next_one, best, offers, TRIP)


async def test_silent_guide_leaves_the_map():
    class Silent(Guide):
        async def __call__(self, tool, question):
            raise ProviderError("down")

    [site] = await campsites(Silent(), on_map(1, 45.4, name="Fusina")).search(WEEK, VENICE)
    assert site.provider == "openstreetmap"


async def test_busy_map_does_not_stop_the_trip():
    [site] = await campsites(status=504).search(WEEK, SPLIT)
    assert (site.name, site.total_price) == ("Kemping do wybrania", IN_SPLIT)
    assert site.url.endswith("query=camping+near+Split%2C+Croatia")
    assert site.conditions == ["Lista kempingów nie odpowiada, wybierz go na mapie"]
    with pytest.raises(ProviderError):
        await campsites().search(WEEK, Place("Atlantis", "Greece", None, None))


async def test_tolls_are_those_of_a_van():
    classes = []

    def answer(request: httpx.Request) -> httpx.Response:
        classes.append(request.url.params["vehicle_class"])
        return httpx.Response(200, json={"items": [], "route_countries": ["AT"], "partial": False})

    source = OpenVan(httpx.AsyncClient(transport=httpx.MockTransport(answer)))
    ends = PLACES["Wiedeń"], PLACES["Wenecja"]
    await source.tolls(*ends, "camper")
    await source.tolls(*ends)
    assert classes == ["van", "car"]


def test_note_about_a_camper():
    query = road_query(TRIP)
    assert (query.vehicle, query.fuel, query.consumption) == ("camper", "diesel", 11)
    # The car from their profile says nothing about the camper.
    thirsty = TRIP.updated(BriefChanges(camper=Camper(hired=False, consumption=13)))
    assert road_query(thirsty).consumption == 13
    assert searched_part(TRIP) != searched_part(thirsty)
    # Hotels have ratings and stars, and campsites here have none.
    picky = TRIP.model_copy(update={"min_rating": "8.0", "min_stars": 4})
    stays = picky.stay_query(START, END, "8.5")
    assert (stays.camping, stays.min_rating, stays.min_stars) == (True, None, None)
    assert "origins" in TRIP.model_copy(update={"origins": []}).missing()


def test_hire_costs_more_in_the_summer():
    assert usual_hire(date(2027, 6, 30)) == LOW_SEASON
    assert usual_hire(date(2027, 7, 1)) == usual_hire(date(2027, 8, 31)) == HIGH_SEASON


class Camps(FakeEngine):
    """Two campsites in every town, on any days."""

    async def stays(self, query, around=None):
        assert query.camping and around is None
        self.stay_queries.append(query)
        offers = [
            StayOffer(
                provider="buscatucamping",
                seller="BuscaTuCamping",
                total_price=200 * query.nights,
                price_estimated=True,
                currency="PLN",
                url=f"https://guide.example/{name}",
                name=name,
                city=query.destination,
                stay_type="campsite",
                check_in=query.check_in,
                check_out=query.check_out,
                conditions=["Otwarty w tym terminie"],
            )
            for name in ("Near", "Far")
        ]
        return StayResults(offers=offers, price_floor_confirmed=True)

    async def polish_name(self, city, country):
        return city


def engine() -> Camps:
    return with_roads(Camps([], []))


async def test_one_variant_with_the_hire_and_a_campsite():
    source = engine()
    found = await find_offers(source, TRIP, print)
    [(kind, pair)] = found.suggestions.items()
    assert (kind, pair.stay.name) == ("cheapest", "Near")
    # Eight days: the camper goes back on the morning after the last one.
    road = pair.road
    assert (road.hire_price, road.hire_days, road.hire_estimated) == (HIRE, 8, True)
    assert road.total_price == road.fuel_price + road.fees_price + HIRE
    assert pair.total == road.total_price + 1400
    assert cautions(pair, people=6) == ["szacunek, nie oferta: wynajem kampera i kempingi"]
    assert len(source.stay_queries) == 1 and found.airbnb_url is None

    offer = TRIP.model_copy(update={"camper": Camper(price_per_day=500)})
    found = await find_offers(engine(), offer, print)
    assert (found.road.hire_price, found.road.hire_estimated) == (4000, False)
    own = TRIP.model_copy(update={"camper": Camper(hired=False)})
    found = await find_offers(engine(), own, print)
    assert found.road.hire_price is None


async def test_route_ideas_and_savings_count_the_camper():
    trip = TRIP.model_copy(update={"route": LOOP})
    found = await find_route_offers(engine(), trip, print)
    [pair] = found.suggestions.values()
    assert [stay.stay_type for stay in pair.stays] == ["campsite"] * 3
    assert pair.total == pair.road.total_price + 1400

    nowhere = TRIP.model_copy(update={"destination": None})
    [vienna], _ = await explore(engine(), nowhere, areas("Wiedeń"), lambda _: None)
    assert (vienna.hire_price, vienna.camper) == (HIRE, True)
    assert vienna.total_price == vienna.road_price + HIRE + 1400

    cheaper = await find_savings(engine(), TRIP.model_copy(update={"budget": 1000}), lambda _: None)
    # Two nights less are two days of the hire less as well.
    [shorter] = [card for card in cheaper.cards if card.kinds == ["shorter"]]
    assert shorter.saved == 2 * (200 + LOW_SEASON)


async def test_from_the_note_to_the_plan(talk):  # noqa: F811
    note = {
        "transport": "camper",
        "origins": ["Warszawa"],
        "destination": "Wiedeń",
        "departure_date": str(START),
        "return_date": str(END),
        "adults": 2,
        "budget": 9000,
    }
    model = Script(
        lines=[
            call("update_trip_brief", changes=note),
            call("search_offers"),
            call("propose_trip", cheapest_why="Najbliżej", sensible=None, comfortable=None),
            AIMessage("Porównaj"),
            AIMessage("Zapisane, chcesz plan?"),
            call("save_day_plan", days=plan_days()),
            AIMessage("Gotowe"),
        ]
    )
    chat = talk(model, monthly_limit_per_user_usd=100, monthly_limit_usd=100)
    chat.engine.stays = Camps([], []).stays
    with_roads(chat.engine)
    view = (await chat.say("kamperem do Wiednia"))[-1]["view"]
    answers = [m.text for m in model.seen[-1] if isinstance(m, ToolMessage)]
    assert f"Hire of the camper {HIRE} PLN for 8 days: an ESTIMATE" in answers[1]
    assert "price ESTIMATED" in answers[1]
    [proposal] = [e["proposal"] for e in view["entries"] if e["role"] == "proposal"]
    [variant] = proposal["variants"]
    assert variant["stay"]["price_estimated"] is True
    assert Decimal(variant["road"]["hire_price"]) == HIRE

    await chat.say("Wybieram", choice="cheapest")
    view = (await chat.say("tak"))[-1]["view"]
    [plan] = [e["plan"] for e in view["entries"] if e["role"] == "plan"]
    assert plan["days"][0]["items"][0]["what"] == "Kamperem: Warszawa – Wiedeń"

    pdf = await chat.client.get(f"/api/conversations/{chat.id}/pdf")
    reader, text = read(pdf.content)
    text = " ".join(text.replace("\xa0", " ").split())
    for words in ("Droga kamperem", "Wynajem kampera 8 dób, szacunek", "Kemping"):
        assert words in text
    assert "https://guide.example/Near" in links(reader)


def test_plan_names_the_camper_between_the_stops_too():
    ride = RideOffer.model_construct(
        mode="car", start="Wiedeń, Austria", end="Wenecja, Włochy", road_km=580, minutes=400
    )
    ride.seller, ride.arrival, ride.from_place = "", None, None
    assert ride_item(ride, "08:00", camper=True)["what"] == "Kamperem: Wiedeń – Wenecja"
    assert ride_item(ride, "08:00")["what"] == "Samochodem: Wiedeń – Wenecja"


async def test_camper_in_the_note_by_hand(talk):  # noqa: F811
    chat = talk(Script(lines=[]))
    chat.id = (await chat.client.post("/api/conversations")).json()["id"]
    url = f"/api/conversations/{chat.id}/note"
    camper = {"hired": True, "consumption": None, "price_per_day": 650}
    view = (await chat.client.patch(url, json={"transport": "camper", "camper": camper})).json()
    assert (view["brief"]["transport"], view["brief"]["camper"]) == ("camper", camper)
