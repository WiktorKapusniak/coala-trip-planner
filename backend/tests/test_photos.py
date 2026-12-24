import json
from typing import Any

import httpx
import pytest
from sqlalchemy import delete, update

from app import db
from app.main import app
from app.models import PlacePhoto
from app.photos.commons import CommonsPhotos
from app.photos.finder import TRY_AGAIN, PhotoFinder
from app.photos.schemas import Photo, PhotoSize, Subject
from app.photos.unsplash import UnsplashPhotos
from app.search.places import Place
from app.search.providers.base import PlaceError, ProviderError

CATANIA = Subject("Catania", "Italy", 37.5, 15.09, 40)


def file(title: str, width: int = 4000, height: int = 2500, awards: str = "") -> dict[str, Any]:
    name = title.replace(" ", "_")
    info = {
        "mime": "image/jpeg",
        "width": width,
        "height": height,
        "thumburl": f"https://upload.wikimedia.org/thumb/a/ab/{name}/960px-{name}",
        "descriptionurl": f"https://commons.wikimedia.org/wiki/File:{name}",
        "extmetadata": {
            "Artist": {"value": '<a href="//x">Jan  Kowalski</a>'},
            "LicenseShortName": {"value": "CC BY-SA 4.0"},
            "Assessments": {"value": awards},
        },
    }
    return {"title": f"File:{title}", "index": 1, "imageinfo": [info]}


def claims(latitude: float, picture: str | None) -> dict[str, Any]:
    def claim(value: Any) -> list[dict[str, Any]]:
        return [{"mainsnak": {"datavalue": {"value": value}}}]

    found = {"P625": claim({"latitude": latitude, "longitude": 15.09})}
    return {"claims": found | ({"P18": claim(picture)} if picture else {})}


class Wikimedia:
    """Two cities with one name, the picture of the right one and the awarded photos."""

    def __init__(self, own: list[dict[str, Any]], awarded: list[dict[str, Any]]) -> None:
        self.own, self.awarded = own, awarded
        self.titles: str | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        asked = request.url.params
        if asked["action"] == "wbsearchentities":
            return httpx.Response(200, json={"search": [{"id": "Q1"}, {"id": "Q2"}]})
        if asked["action"] == "wbgetentities":
            both = {"Q1": claims(-33.0, "Far away.jpg"), "Q2": claims(37.5, "Main.jpg")}
            return httpx.Response(200, json={"entities": both})
        self.titles = asked.get("titles", self.titles)
        pages = self.own if "titles" in asked else self.awarded
        return httpx.Response(200, json={"query": {"pages": pages}})


async def commons(answer) -> Photo | None:
    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        return await CommonsPhotos(client).find(CATANIA)


async def test_picture_of_the_right_city():
    source = Wikimedia([file("Main.jpg", width=3000, height=2000)], [])
    photo = await commons(source)
    assert source.titles == "File:Main.jpg"
    assert photo is not None
    assert (photo.author, photo.licence) == ("Jan Kowalski", "CC BY-SA 4.0")
    assert [size.width for size in photo.sizes] == [960, 1280, 1920]
    assert photo.sizes[1].url.endswith("/1280px-Main.jpg")


@pytest.mark.parametrize(
    ("own", "awarded", "expected"),
    [
        # An awarded view is better than an ordinary main picture.
        ("Main.jpg", file("Panorama of Catania.jpg", awards="featured"), "Panorama_of_Catania.jpg"),
        ("Collage of Catania.jpg", file("Catania skyline.jpg", awards="quality"), "skyline.jpg"),
        # Birds get awards too.
        ("Main.jpg", file("Sparrow in Catania.jpg", awards="featured"), "Main.jpg"),
        ("Map of Catania.jpg", file("Sparrow in Catania.jpg", awards="featured"), None),
    ],
)
async def test_best_photo(own, awarded, expected):
    photo = await commons(Wikimedia([file(own)], [awarded]))
    assert photo.page.endswith(expected) if expected else photo is None


@pytest.mark.parametrize("size", [{"width": 1200, "height": 800}, {"width": 2500, "height": 3500}])
async def test_small_and_upright_photos_are_refused(size):
    assert await commons(Wikimedia([file("Main.jpg", **size)], [])) is None


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(429, text="too many requests"),
        httpx.Response(200, json={"error": {"code": "cirrussearch-too-busy-error"}}),
    ],
)
async def test_busy_wikimedia_is_an_error(answer):
    with pytest.raises(ProviderError):
        await commons(lambda _: answer)


def shot(slug: str, width: int = 5000) -> dict[str, Any]:
    return {
        "slug": slug,
        "width": width,
        "height": 3000,
        "urls": {"raw": f"https://images.unsplash.com/{slug}?ixid=1"},
        "links": {
            "html": f"https://unsplash.com/photos/{slug}",
            "download_location": f"https://api.unsplash.com/photos/{slug}/download",
        },
        "user": {"name": "Anna Nowak"},
    }


async def test_unsplash_shows_the_place_and_counts_the_use():
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        shots = [shot("rome-at-night"), shot("small-catania", 900), shot("catania-italy")]
        return httpx.Response(200, json={"results": shots})

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        photo = await UnsplashPhotos(client, "key").find(CATANIA)
    assert photo is not None
    assert photo.sizes[0].url.startswith("https://images.unsplash.com/catania-italy?ixid=1&w=640")
    assert photo.page.endswith("?utm_source=trip_planner&utm_medium=referral")
    assert asked[0].headers["Authorization"] == "Client-ID key"
    assert asked[1].url.path == "/photos/catania-italy/download"


PHOTO = Photo(
    sizes=[PhotoSize(url="https://example.com/1.jpg", width=960)],
    width=4000,
    height=2500,
    author="Jan Kowalski",
    page="https://example.com",
    source="Wikimedia Commons",
)


class Places:
    async def resolve(self, text: str) -> Place:
        if text == "Nigdzie":
            raise PlaceError("Unknown place")
        return Place("Catania", "Italy", 37.5, 15.09)


class Source:
    def __init__(self, *answers: Photo | Exception | None) -> None:
        self.answers = list(answers)
        self.subjects: list[Subject] = []

    async def find(self, subject: Subject) -> Photo | None:
        self.subjects.append(subject)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
async def finder(database):
    async with db.SessionFactory() as session:
        await session.execute(delete(PlacePhoto))
        await session.commit()
    yield lambda *sources: PhotoFinder(Places(), sources, db.SessionFactory)
    await db.engine.dispose()


async def test_photo_stays_the_same(finder):
    source = Source(PHOTO)
    assert await finder(source).find("Katania, Włochy") == PHOTO
    # Another process, so only the database can know it.
    assert await finder(source).find("Katania, Włochy") == PHOTO
    assert source.subjects == [CATANIA]


async def test_next_source_and_a_sight(finder):
    first, second = Source(ProviderError("down")), Source(PHOTO)
    assert await finder(first, second).find("Mount Etna", "Katania, Włochy") == PHOTO
    assert second.subjects == [Subject("Mount Etna", "Italy", 37.5, 15.09, 200)]


async def test_failure_is_not_remembered_but_a_missing_photo_is(finder):
    source = Source(ProviderError("down"), None, PHOTO)
    photos = finder(source)
    assert await photos.find("Katania") is None
    assert await photos.find("Katania") is None
    assert await photos.find("Katania") is None
    assert len(source.subjects) == 2
    async with db.SessionFactory() as session:
        old = PlacePhoto.checked_at - TRY_AGAIN
        await session.execute(update(PlacePhoto).values(checked_at=old))
        await session.commit()
    assert await photos.find("Katania") == PHOTO


async def test_unknown_place_has_no_photo(finder):
    assert await finder(Source()).find("Nigdzie") is None


async def test_address_of_a_photo(finder):
    app.state.photos = finder(Source(PHOTO))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
        answer = await client.get("/api/photos", params={"place": "Katania"})
        assert json.loads(answer.text) == PHOTO.model_dump()
        assert (await client.get("/api/photos", params={"place": ""})).status_code == 422
