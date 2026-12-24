"""Photos from Wikimedia Commons, free and without a key.

Wikidata says which picture stands for a place, and people on Commons vote for the best photos.
"""

import asyncio
import html
import math
import re
from collections.abc import Iterable
from typing import Any

import httpx

from app.photos.schemas import Photo, PhotoSize, Subject
from app.search.providers.base import ProviderError

WIKIDATA = "https://www.wikidata.org/w/api.php"
COMMONS = "https://commons.wikimedia.org/w/api.php"
HEADERS = {"User-Agent": "trip-photos/1.0 (python-httpx)"}
# Codes of Wikidata: the main picture, a view from the air, the coordinates.
PICTURE, AERIAL, POINT = "P18", "P8592", "P625"
# "Commons quality assessment is featured picture or quality image".
AWARDED = "haswbstatement:P6731=Q63348049|P6731=Q63348069"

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
    r"collage|montage|\bmaps?\b|\bflag|coat of arms|\blogo|interior|inside|ceiling|\bplan\b"
    r"|satellite|\bISS\b|sentinel|landsat|\b1[89]\d\d\b|black and white|engraving|painting",
    re.I,
)


class CommonsPhotos:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client
        # They ask to send few questions at a time, and a set of cards asks about five places.
        self._turn = asyncio.Semaphore(3)

    async def find(self, subject: Subject) -> Photo | None:
        claims = await self._claims(subject)
        if claims is None:
            return None
        own = [*_values(claims, PICTURE), *_values(claims, AERIAL)]
        named, awarded = await asyncio.gather(
            self._files({"titles": "|".join(f"File:{name}" for name in own[:4])})
            if own
            else _none(),
            self._files(
                {
                    "generator": "search",
                    "gsrnamespace": 6,
                    "gsrlimit": 50,
                    "gsrsearch": f'intitle:"{subject.name}" {AWARDED}',
                }
            ),
        )
        try:
            # max() keeps the first of equal ones, so the picture of Wikidata wins a tie.
            rated = [(_rate(file, True), file) for file in named]
            rated += [(_rate(file, False), file) for file in awarded]
            points, best = max(rated, key=lambda pair: pair[0], default=(0, None))
            return _photo(best) if best and points else None
        except (KeyError, IndexError, TypeError, ValueError) as error:
            raise ProviderError("Wikimedia Commons: unexpected answer") from error

    async def _claims(self, subject: Subject) -> dict[str, Any] | None:
        """What Wikidata knows about the place. Many have the same name, so the point decides."""
        found = await self._get(
            WIKIDATA,
            {
                "action": "wbsearchentities",
                "search": subject.name,
                "language": "en",
                "limit": 7,
            },
        )
        ids = [item["id"] for item in found.get("search", [])]
        if not ids:
            return None
        answer = await self._get(
            WIKIDATA, {"action": "wbgetentities", "ids": "|".join(ids), "props": "claims"}
        )
        entities = [answer.get("entities", {}).get(item, {}).get("claims") or {} for item in ids]
        near = [
            claims
            for claims in entities
            if any(_km(subject, point) <= subject.radius_km for point in _values(claims, POINT))
        ]
        return next((claims for claims in near if _values(claims, PICTURE)), None)

    async def _files(self, question: dict[str, Any]) -> list[dict[str, Any]]:
        answer = await self._get(
            COMMONS,
            {
                "action": "query",
                "prop": "imageinfo",
                "iiprop": "url|size|mime|extmetadata",
                "iiurlwidth": WIDTHS[0],
                "iiextmetadatafilter": "Artist|LicenseShortName|Assessments",
                **question,
            },
        )
        pages = answer.get("query", {}).get("pages", [])
        return sorted(
            (page for page in pages if page.get("imageinfo")),
            key=lambda page: page.get("index", 0),
        )

    async def _get(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        params = {"format": "json", "formatversion": 2, **params}
        try:
            async with self._turn:
                response = await self._client.get(url, params=params, headers=HEADERS, timeout=10)
            response.raise_for_status()
            answer = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise ProviderError("Wikimedia does not answer") from error
        if "error" in answer:  # "too busy" comes with the status 200
            raise ProviderError(f"Wikimedia: {answer['error'].get('code')}")
        return answer


async def _none() -> list[dict[str, Any]]:
    return []


def _values(claims: dict[str, Any], code: str) -> Iterable[Any]:
    snaks = [claim["mainsnak"] for claim in claims.get(code, [])]
    return [snak["datavalue"]["value"] for snak in snaks if "datavalue" in snak]


def _km(subject: Subject, point: dict[str, Any]) -> float:
    """Good enough for a few hundred kilometres."""
    north = math.radians(point["latitude"] - subject.latitude)
    east = math.radians(point["longitude"] - subject.longitude)
    return 6371 * math.hypot(north, east * math.cos(math.radians(subject.latitude)))


def _rate(file: dict[str, Any], own: bool) -> int:
    """0 when the photo is not good enough. `own` is one that Wikidata gives for the place."""
    info, title = file["imageinfo"][0], file["title"]
    awards = _text(info, "Assessments")
    view = bool(VIEW.search(title))
    if (
        info["mime"] != "image/jpeg"
        or info["width"] < MIN_WIDTH
        or not RATIO[0] <= info["width"] / info["height"] <= RATIO[1]
        or UNFIT.search(title)
        or not (own or view)
    ):
        return 0
    return 3 * own + 3 * ("featured" in awards) + 2 * ("quality" in awards) + 2 * view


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
        licence=_text(info, "LicenseShortName") or None,
    )


def _text(info: dict[str, Any], name: str) -> str:
    """The values are pieces of HTML, such as a link to the page of the author."""
    value = str(info.get("extmetadata", {}).get(name, {}).get("value", ""))
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", value)).split())
