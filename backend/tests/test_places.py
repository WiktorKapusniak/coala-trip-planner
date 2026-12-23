import httpx
import pytest

from app.search.places import PlaceResolver
from app.search.providers.base import PlaceError


def resolver(handler) -> PlaceResolver:
    return PlaceResolver(httpx.AsyncClient(transport=httpx.MockTransport(handler)))


async def test_polish_name_becomes_an_english_one():
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        if request.url.path.endswith("search"):
            return httpx.Response(200, json={"results": [{"id": 3169070}]})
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
