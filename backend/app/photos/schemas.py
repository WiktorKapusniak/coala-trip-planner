import math
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel

CITY_KM = 40
# As far as people go for a day.
SIGHT_KM = 200


class PhotoSize(BaseModel):
    url: str
    width: int


class Photo(BaseModel):
    """One picture of a place. The file stays on the site it comes from."""

    sizes: list[PhotoSize]  # the smallest first
    width: int
    height: int
    # What stays when the photo is cut to a low strip: 0 is its top, 100 its bottom.
    focus: int = 50
    # The sources ask to name the author next to the photo.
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
    # True for something to see around the city that has the point above.
    sight: bool = False

    @property
    def reach_km(self) -> int:
        return SIGHT_KM if self.sight else CITY_KM

    def is_near(self, latitude: float, longitude: float) -> bool:
        """Many places have the same name, so a photo has to be from around the right point."""
        return self.km_to(latitude, longitude) <= self.reach_km

    def km_to(self, latitude: float, longitude: float) -> float:
        """Good enough for a few hundred kilometres."""
        north = math.radians(latitude - self.latitude)
        east = math.radians(longitude - self.longitude)
        return 6371 * math.hypot(north, east * math.cos(math.radians(self.latitude)))


class PhotoSource(Protocol):
    async def find(self, subject: Subject) -> Photo | None:
        """None when the source has nothing good. Raises ProviderError when it does not answer."""
        ...
