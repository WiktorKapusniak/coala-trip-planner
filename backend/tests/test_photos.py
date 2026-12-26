import json
from typing import Any

import httpx
import pytest
from sqlalchemy import delete, update

from app import db
from app.main import app
from app.models import PlacePhoto
from app.photos.chosen import ChosenPhotos
from app.photos.commons import CommonsPhotos
from app.photos.finder import TRY_AGAIN, PhotoFinder
from app.photos.schemas import Photo, PhotoSize, Subject
from app.photos.unsplash import UnsplashPhotos
from app.search.places import Place
from app.search.providers.base import PlaceError, ProviderError

CATANIA = Subject("Catania", "Italy", 37.5, 15.09)


def file(
    title: str,
    width: int = 4000,
    height: int = 2500,
    awards: str = "",
    licence: str = "CC BY-SA 4.0",
) -> dict[str, Any]:
    name = title.replace(" ", "_")
    info = {
        "mime": "image/jpeg",
        "width": width,
        "height": height,
        "thumburl": f"https://upload.wikimedia.org/thumb/a/ab/{name}/960px-{name}",
        "descriptionurl": f"https://commons.wikimedia.org/wiki/File:{name}",
        "extmetadata": {
            "Artist": {"value": '<a href="//x">Jan  Kowalski</a>'},
            "LicenseShortName": {"value": licence},
            "Assessments": {"value": awards},
        },
    }
    return {"title": f"File:{title}", "index": 1, "imageinfo": [info]}


def page(title: str, latitude: float, picture: str | None) -> dict[str, Any]:
    found = {"title": title, "coordinates": [{"lat": latitude, "lon": 15.09}]}
    return found | ({"pageimage": picture} if picture else {})


class Wikimedia:
    """Two cities with one name, the picture of the right one and the awarded photos nearby."""

    def __init__(self, own: dict[str, Any] | None, *awarded: dict[str, Any]) -> None:
        self.own, self.awarded = own, list(awarded)
        self.asked: list[httpx.QueryParams] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        asked = request.url.params
        self.asked.append(asked)
        if request.url.host == "en.wikipedia.org":
            pages = [page("Catania", -33.0, "Far.jpg"), page("Catania, Italy", 37.5, "Main.jpg")]
        elif "titles" in asked:
            pages = [self.own] if self.own else []
        else:
            pages = self.awarded
        return httpx.Response(200, json={"query": {"pages": pages}})


async def commons(answer, subject: Subject = CATANIA) -> Photo | None:
    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        return await CommonsPhotos(client).find(subject)


async def test_picture_of_the_right_city():
    source = Wikimedia(file("Main.jpg", width=3000, height=2000))
    photo = await commons(source)
    assert [asked["titles"] for asked in source.asked] == [
        "Catania, Italy|Catania",
        "File:Main.jpg",
    ]
    assert photo is not None
    assert (photo.author, photo.licence) == ("Jan Kowalski", "CC BY-SA 4.0")
    assert [size.width for size in photo.sizes] == [960, 1280, 1920]
    assert photo.sizes[1].url.endswith("/1280px-Main.jpg")


@pytest.mark.parametrize(
    "own",
    [
        None,
        file("Catania collage.jpg"),
        file("Main.jpg", width=1580, height=900),
        file("Main.jpg", width=2500, height=3500),
        file("Main.jpg", licence="Resolution restricted-by-sa"),
    ],
)
async def test_awarded_view_instead_of_an_unfit_picture(own):
    good = file("Panorama of Catania.jpg", awards="featured")
    # Birds get awards too, and another view waits behind the better one.
    others = [file("Sparrow in Catania.jpg", awards="featured"), file("View of Catania.jpg")]
    source = Wikimedia(own, *others, good)
    photo = await commons(source)
    assert photo is not None and photo.page.endswith("Panorama_of_Catania.jpg")
    assert "nearcoord:10km,37.5,15.09" in source.asked[-1]["gsrsearch"]
    assert await commons(Wikimedia(own, others[0])) is None


async def test_article_without_coordinates():
    """Matera has none. There the country in the title says that it is the right place."""
    source = Wikimedia(file("Main.jpg"))

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.host != "en.wikipedia.org":
            return source(request)
        pages = [{"title": "Catania", "pageimage": "Main.jpg"}]
        moved = [{"from": "Catania, Italy", "to": "Catania"}]
        redirects = moved if "Italy" in request.url.params["titles"] else []
        return httpx.Response(200, json={"query": {"pages": pages, "redirects": redirects}})

    photo = await commons(answer)
    assert photo is not None and photo.page.endswith("Main.jpg")
    assert await commons(answer, Subject("Catania", "Australia", 37.5, 15.09)) is None


async def test_sight_without_an_article():
    beach = Subject("Playa de Papagayo", "Spain", 28.84, -13.79, True)
    source = Wikimedia(None, file("Playa de Papagayo.jpg"), file("Beach.jpg", awards="quality"))
    photo = await commons(source, beach)
    assert photo is not None and photo.page.endswith("Beach.jpg")
    assert source.asked[-1]["gsrsearch"] == '"Playa de Papagayo" nearcoord:200km,28.84,-13.79'
    assert len(source.asked) == 2


async def test_place_with_that_name_only_far_away():
    here = Subject("Catania", "Italy", 50.0, 20.0)
    assert await commons(Wikimedia(file("Main.jpg")), here) is None


async def test_limit_of_questions_is_waited_for(monkeypatch):
    waits = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr("app.photos.commons.asyncio.sleep", sleep)
    source = Wikimedia(file("Main.jpg"))
    limits = [httpx.Response(429, headers={"Retry-After": "48"})]
    photo = await commons(lambda request: limits.pop() if limits else source(request))
    assert photo is not None and waits == [48]
    with pytest.raises(ProviderError):
        await commons(lambda _: httpx.Response(429))


async def test_busy_wikimedia_is_an_error(monkeypatch):
    monkeypatch.setattr("app.photos.commons.SHORT_WAIT", 0)
    busy = {"error": {"code": "cirrussearch-too-busy-error"}}
    with pytest.raises(ProviderError, match="too-busy"):
        await commons(lambda _: httpx.Response(200, json=busy))


async def test_photos_chosen_by_hand():
    chosen = ChosenPhotos()
    catania = await chosen.find(CATANIA)
    assert catania is not None
    # A suburb gets the photo of its city, a sight only its own.
    assert await chosen.find(Subject("Aci Castello", "Italy", 37.55, 15.14)) == catania
    assert await chosen.find(Subject("Teatro Massimo Bellini", "Italy", 37.5, 15.09, True)) is None
    etna = await chosen.find(Subject("Mount Etna", "Italy", 37.5, 15.09, True))
    assert etna is not None and etna != catania
    assert await chosen.find(Subject("Catania", "Australia", -33.0, 151.0)) is None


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
    assert second.subjects == [Subject("Mount Etna", "Italy", 37.5, 15.09, True)]


async def test_failure_is_not_remembered_but_a_missing_photo_is(finder):
    source = Source(ProviderError("down"), None, PHOTO)
    photos = finder(source)
    with pytest.raises(ProviderError):
        await photos.find("Katania")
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
