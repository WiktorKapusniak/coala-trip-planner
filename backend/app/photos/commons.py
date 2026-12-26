"""Photos from Wikimedia Commons, free and without a key.

Wikipedia knows where a place is and which picture stands for it. When that one is a collage or too
small, a photo awarded by the community and taken nearby takes its place.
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
            page = await self._page(subject)
            if page is None:
                return None
            if name := page.get("pageimage"):
                own = await self._files({"titles": f"File:{name}"})
                if own and _fits(own[0]):
                    return _photo(own[0])
            point = page["coordinates"][0]
            awarded = await self._files(
                {
                    "generator": "search",
                    "gsrnamespace": 6,
                    "gsrlimit": 50,
                    # Only one word: with OR between more of them the other conditions find nothing.
                    "gsrsearch": f"view nearcoord:10km,{point['lat']},{point['lon']} {AWARDED}",
                }
            )
            views = [file for file in awarded if VIEW.search(file["title"]) and _fits(file)]
            # The best award first. max() keeps the order of the search for the rest.
            best = max(views, key=_is_featured, default=None)
            return _photo(best) if best else None
        except (KeyError, IndexError, TypeError, ValueError, AttributeError) as error:
            raise ProviderError("Wikimedia: unexpected answer") from error

    async def _page(self, subject: Subject) -> dict[str, Any] | None:
        """The article about the place, which has to be about the right one of the same name."""
        titles = [subject.name]
        if subject.country and not subject.sight:
            titles.insert(0, f"{subject.name}, {subject.country}")  # "Split" alone is a list
        answer = await self._get(
            WIKIPEDIA,
            {
                "titles": "|".join(titles),
                "redirects": 1,
                "prop": "coordinates|pageimages",
                "piprop": "name",
            },
        )
        points = [(p, p["coordinates"][0]) for p in _pages(answer) if p.get("coordinates")]
        near = [page for page, point in points if subject.is_near(point["lat"], point["lon"])]
        return next((page for page in near if page.get("pageimage")), near[0] if near else None)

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
                response = await self._ask(url, params)
                if response.status_code == 429:
                    wait = int(response.headers.get("Retry-After", 5))
                    await asyncio.sleep(min(wait, LONGEST_WAIT))
                    response = await self._ask(url, params)
            response.raise_for_status()
            answer = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise ProviderError("Wikimedia does not answer") from error
        if "error" in answer:  # "too busy" comes with the status 200
            raise ProviderError(f"Wikimedia: {answer['error'].get('code')}")
        return answer

    async def _ask(self, url: str, params: dict[str, Any]) -> httpx.Response:
        return await self._client.get(url, params=params, headers=HEADERS, timeout=15)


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


def _is_featured(file: dict[str, Any]) -> bool:
    return "featured" in _text(file["imageinfo"][0], "Assessments")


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
