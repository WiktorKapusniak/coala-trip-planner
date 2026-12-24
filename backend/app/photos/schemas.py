from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel


class PhotoSize(BaseModel):
    url: str
    width: int


class Photo(BaseModel):
    """One picture of a place. The file stays on the site it comes from."""

    sizes: list[PhotoSize]  # the smallest first
    width: int
    height: int
    # Both sources ask to name the author next to the photo.
    author: str
    page: str
    source: str
    licence: str | None = None


@dataclass(frozen=True)
class Subject:
    """What should be in the picture."""

    name: str  # in English, such as "Catania" or "Mount Etna"
    country: str | None
    latitude: float
    longitude: float
    # How far from the point above it may be. A sight is around the city, not in its middle.
    radius_km: float


class PhotoSource(Protocol):
    async def find(self, subject: Subject) -> Photo | None:
        """None when the source has nothing good. Raises ProviderError when it does not answer."""
        ...
