import httpx
import pytest

from app.search.places import PlaceResolver, area_kind, choose
from app.search.providers.base import PlaceError


def town(number: int, name: str, country: str, people: int = 0, code: str = "PPLC") -> dict:
    return {
        "id": number,
        "name": name,
        "country": country,
        "population": people,
        "feature_code": code,
    }


def resolver(handler) -> PlaceResolver:
    return PlaceResolver(httpx.AsyncClient(transport=httpx.MockTransport(handler)))


async def test_polish_name_becomes_an_english_one():
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        if request.url.path.endswith("search"):
            return httpx.Response(
                200, json={"results": [town(3169070, "Rzym", "Włochy", 2_300_000)]}
            )
        city = {"name": "Rome", "country": "Italy", "latitude": 41.9, "longitude": 12.5}
        return httpx.Response(200, json=city)

    places = resolver(answer)
    rome = await places.resolve("Rzym")
    assert (rome.name, rome.country) == ("Rome", "Italy")
    await places.resolve("rzym")
    assert len(asked) == 2  # the second question came from memory


async def test_unknown_place():
    with pytest.raises(PlaceError):
        await resolver(lambda _: httpx.Response(200, json={})).resolve("Xyzzqq")


async def test_airport_code_needs_no_lookup():
    assert (await resolver(lambda _: httpx.Response(500)).resolve("WAW")).name == "WAW"


@pytest.mark.parametrize("name", ["Modlin", "Warszawa Modlin", "lotnisko Modlin"])
async def test_polish_airport_names(name):
    assert (await resolver(lambda _: httpx.Response(500)).resolve(name)).name == "WMI"


def test_similar_names_do_not_win():
    kosti = town(1, "Kosti", "Sudan", 345_000)
    kos = town(2, "Kos", "Grecja", 17_000, "PPLA3")
    assert choose("Kos", "", [kosti, kos]) == kos
    garden = town(6, "Göteborgs Botaniska Trädgård", "Szwecja", code="PRK")
    assert choose("Göteborg", "", [garden]) is None
    paris, texas = town(3, "Paryż", "Francja", 2_100_000), town(4, "Paris", "USA", 24_000)
    assert choose("Paris", "", [paris, texas]) == paris
    assert choose("Paris", "USA", [paris, texas]) == texas


async def test_continents_countries_and_big_islands_are_not_cities():
    europe = town(1, "Europa", "", code="CONT")
    places = resolver(lambda _: httpx.Response(200, json={"results": [europe]}))
    with pytest.raises(PlaceError, match="kontynent"):
        await places.resolve("Europa")
    assert area_kind(town(2, "Kreta", "Grecja", 623_000, "ISL")) == "duża wyspa"
    assert area_kind(town(3, "Grecja", "Grecja", 10_000_000, "PCLI")) == "kraj"
    assert area_kind(town(4, "Santoryn", "Grecja", 15_000, "ISL")) is None
    assert area_kind(town(5, "Malta", "Malta", 500_000, "PCLI")) is None
