"""Photos of popular places picked by hand, so the best known ones need no source and no luck."""

from pathlib import Path

from pydantic import BaseModel, TypeAdapter

from app.photos.schemas import Photo, Subject
from app.search.places import plain

FILE = Path(__file__).parent / "chosen.json"


class Chosen(BaseModel):
    name: str
    latitude: float
    longitude: float
    # The photo is good for a city this near. An island has more towns than one.
    radius_km: float
    photo: Photo


class ChosenPhotos:
    def __init__(self) -> None:
        self._all = TypeAdapter(list[Chosen]).validate_json(FILE.read_bytes())

    async def find(self, subject: Subject) -> Photo | None:
        near = [c for c in self._all if subject.is_near(c.latitude, c.longitude)]
        named = [c for c in near if plain(c.name) == plain(subject.name)]
        if named or subject.sight:
            return named[0].photo if named else None

        def distance(chosen: Chosen) -> float:
            return subject.km_to(chosen.latitude, chosen.longitude)

        fitting = [c for c in near if distance(c) <= c.radius_km]
        return min(fitting, key=distance).photo if fitting else None
