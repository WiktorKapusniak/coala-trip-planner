"""Photos from Unsplash. They look best, but need a free key: https://unsplash.com/developers"""

import re
from typing import Any
from urllib.parse import urlencode

import httpx

from app.photos.schemas import Photo, PhotoSize, Subject
from app.search.places import plain
from app.search.providers.base import ProviderError

URL = "https://api.unsplash.com"
WIDTHS = (640, 1080, 1920, 2880)
MIN_WIDTH = 2400
# Their guidelines ask for this in every link back.
CREDIT = "?" + urlencode({"utm_source": "trip_planner", "utm_medium": "referral"})


class UnsplashPhotos:
    def __init__(self, client: httpx.AsyncClient, key: str) -> None:
        self._client = client
        self._headers = {"Authorization": f"Client-ID {key}", "Accept-Version": "v1"}

    async def find(self, subject: Subject) -> Photo | None:
        question = {
            "query": " ".join(filter(None, [subject.name, subject.country])),
            "orientation": "landscape",
            "content_filter": "high",
            "per_page": 20,
        }
        answer = await self._get(f"{URL}/search/photos", question)
        try:
            chosen = next((p for p in answer["results"] if _shows(p, subject.name)), None)
            if chosen is None:
                return None
            photo = _photo(chosen)
            used = chosen["links"]["download_location"]
        except (KeyError, TypeError) as error:
            raise ProviderError("Unsplash: unexpected answer") from error
        # Required by the guidelines whenever an app puts a photo to use. Counts as a view.
        await self._get(used)
        return photo

    async def _get(self, url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            response = await self._client.get(url, params=params, headers=self._headers, timeout=8)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise ProviderError("Unsplash does not answer") from error


def _shows(found: dict[str, Any], name: str) -> bool:
    """For an unknown place the search returns pretty photos of somewhere else."""
    tags = [tag.get("title") for tag in found.get("tags") or []]
    texts = [found.get("slug"), found.get("description"), found.get("alt_description"), *tags]
    words = _words(" ".join(filter(None, texts)))
    return found["width"] >= MIN_WIDTH and _words(name) <= words


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", plain(text)))


def _photo(found: dict[str, Any]) -> Photo:
    raw = found["urls"]["raw"]
    joint = "&" if "?" in raw else "?"
    return Photo(
        sizes=[
            PhotoSize(url=f"{raw}{joint}w={w}&q=75&auto=format&fit=max", width=w) for w in WIDTHS
        ],
        width=found["width"],
        height=found["height"],
        author=found["user"]["name"],
        page=found["links"]["html"] + CREDIT,
        source="Unsplash",
    )
