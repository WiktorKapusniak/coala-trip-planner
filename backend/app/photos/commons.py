"""Photos from Wikimedia Commons, free and without a key.

Wikipedia knows where a place is and which picture stands for it. When that one is a collage or too
small, a photo awarded by the community and taken nearby takes its place, and then any with the name
of the place.
"""

import asyncio
import html
import re
from typing import Any

import httpx

from app.photos.schemas import Photo, PhotoSize, Subject
from app.search.providers.base import ProviderError

WIKIPEDIA = "https://en.wikipedia.org/w/api.php"
COMMONS = "https://commons.wikimedia.org/w/api.php"
HEADERS = {"User-Agent": "trip-photos/1.0 (python-httpx)"}
# "Commons quality assessment is featured picture or quality image".
AWARDED = "haswbstatement:P6731=Q63348049|P6731=Q63348069"
# They allow about ten questions a minute and then say how long to wait.
LONGEST_WAIT = 60
SHORT_WAIT = 5

# Commons keeps ready thumbnails only in some widths, and these are among them.
WIDTHS = (960, 1280, 1920, 3840)
MIN_WIDTH = 2000
# Wider ones lose too much when they are cut to a card, and narrower ones too.
RATIO = (1.25, 3.0)

# Awards also go to birds, trains and altars from the place, so the title has to promise a view.
VIEW = re.compile(
    r"panoram|skyline|cityscape|\bviews?\b|aerial|old town|harbou?r|waterfront|seen from"
    r"|\bbay\b|sunset|sunrise|\bcoast",
    re.I,
)
UNFIT = re.compile(
    r"collage|montage|\bmaps?\b|\bflag|coat of arms|\blogo|interior|inside|ceiling|chapel|cappella"
    r"|\bplan\b|satellite|\bISS\b|space|sentinel|landsat|\b1[89]\d\d\b|black and white|engraving"
    r"|painting|\bferry|\btrain|\btram|airport",
    re.I,
)
FREE = re.compile(r"CC|Public domain|FAL|No restrictions", re.I)


class CommonsPhotos:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client
        # One question at a time, so that a wait for the limit stops all of them.
        self._turn = asyncio.Lock()

    async def find(self, subject: Subject) -> Photo | None:
        try:
            picture, point = await self._article(subject)
            if picture:
                own = await self._files({"titles": f"File:{picture}"})
                if own and _fits(own[0]):
                    return _photo(own[0])
            # The name keeps out the next town along the coast. Only one phrase: with OR between
            # more of them the other conditions find nothing.
            name = f'"{subject.name.replace('"', "")}"'
            if point:
                here = f"nearcoord:10km,{point[0]},{point[1]}"
                awarded = await self._search(f"{name} {here} {AWARDED}")
                if best := _best(awarded, views_only=True):
                    return _photo(best)
            here = f"nearcoord:{subject.reach_km}km,{subject.latitude},{subject.longitude}"
            named = await self._search(f"{name} {here}")
            # A beach in the title is enough for that beach. The name of a city is in every title.
            best = _best(named, views_only=not subject.sight)
            return _photo(best) if best else None
        except (KeyError, IndexError, TypeError, ValueError, AttributeError) as error:
            raise ProviderError("Wikimedia: unexpected answer") from error

    async def _article(self, subject: Subject) -> tuple[str | None, tuple[float, float] | None]:
        """The main picture of the article about the place, and where the place is."""
        # "Split" alone is a list of meanings. The country also tells the right one from the others.
        exact = f"{subject.name}, {subject.country}"
        answer = await self._get(
            WIKIPEDIA,
            {
                "titles": subject.name if subject.sight else f"{exact}|{subject.name}",
                "redirects": 1,
                "prop": "coordinates|pageimages",
                "piprop": "name",
            },
        )
        moved = {r["from"]: r["to"] for r in answer.get("query", {}).get("redirects", [])}
        point = None if subject.sight else (subject.latitude, subject.longitude)
        picture = None
        for page in _pages(answer):
            if places := page.get("coordinates"):
                found = (places[0]["lat"], places[0]["lon"])
                if not subject.is_near(*found):
                    continue
                point = found
            elif subject.sight or page["title"] != moved.get(exact, exact):
                continue  # nothing says that it is the right place
            picture = picture or page.get("pageimage")
        return picture, point

    async def _search(self, words: str) -> list[dict[str, Any]]:
        return await self._files(
            {"generator": "search", "gsrnamespace": 6, "gsrlimit": 50, "gsrsearch": words}
        )

    async def _files(self, question: dict[str, Any]) -> list[dict[str, Any]]:
        answer = await self._get(
            COMMONS,
            {
                "prop": "imageinfo",
                "iiprop": "url|size|mime|extmetadata",
                "iiurlwidth": WIDTHS[0],
                "iiextmetadatafilter": "Artist|LicenseShortName|Assessments",
                **question,
            },
        )
        files = [page for page in _pages(answer) if page.get("imageinfo")]
        return sorted(files, key=lambda file: file.get("index", 0))

    async def _get(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        params = {"action": "query", "format": "json", "formatversion": 2, **params}
        try:
            async with self._turn:
                answer = await self._ask(url, params)
                if "error" in answer:
                    await asyncio.sleep(min(answer.get("wait", SHORT_WAIT), LONGEST_WAIT))
                    answer = await self._ask(url, params)
        except (httpx.HTTPError, ValueError) as error:
            raise ProviderError("Wikimedia does not answer") from error
        if "error" in answer:
            raise ProviderError(f"Wikimedia: {answer['error'].get('code')}")
        return answer

    async def _ask(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        response = await self._client.get(url, params=params, headers=HEADERS, timeout=15)
        if response.status_code == 429:
            wait = int(response.headers.get("Retry-After", SHORT_WAIT))
            return {"error": {"code": "too many questions"}, "wait": wait}
        response.raise_for_status()
        return response.json()  # a busy search answers with an "error" and the status 200


def _pages(answer: dict[str, Any]) -> list[dict[str, Any]]:
    return answer.get("query", {}).get("pages", [])


def _fits(file: dict[str, Any]) -> bool:
    """Sharp on a large screen, wide enough for a card, showing the place and free to use."""
    info = file["imageinfo"][0]
    return (
        info["mime"] == "image/jpeg"
        and info["width"] >= MIN_WIDTH
        and RATIO[0] <= info["width"] / info["height"] <= RATIO[1]
        and not UNFIT.search(file["title"])
        and bool(FREE.match(_text(info, "LicenseShortName")))
    )


def _best(files: list[dict[str, Any]], views_only: bool) -> dict[str, Any] | None:
    fitting = [f for f in files if _fits(f) and (not views_only or VIEW.search(f["title"]))]
    # max() keeps the order of the search among those with the same award.
    return max(fitting, key=_award, default=None)


def _award(file: dict[str, Any]) -> int:
    awards = _text(file["imageinfo"][0], "Assessments")
    return 2 if "featured" in awards else 1 if awards else 0


def _photo(file: dict[str, Any]) -> Photo:
    info = file["imageinfo"][0]
    small = f"/{WIDTHS[0]}px-"
    if small not in info["thumburl"]:
        raise ValueError(info["thumburl"])
    return Photo(
        sizes=[
            PhotoSize(url=info["thumburl"].replace(small, f"/{width}px-"), width=width)
            for width in WIDTHS
            if width < info["width"]
        ],
        width=info["width"],
        height=info["height"],
        author=_text(info, "Artist")[:80] or "Wikimedia Commons",
        page=info["descriptionurl"],
        source="Wikimedia Commons",
        licence=_text(info, "LicenseShortName"),
    )


def _text(info: dict[str, Any], name: str) -> str:
    """The values are pieces of HTML, such as a link to the page of the author."""
    value = str(info.get("extmetadata", {}).get(name, {}).get("value", ""))
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", value)).split())
