"""One photo for a place, always the same one: the first good answer is saved in the database."""

import asyncio
import logging
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import PlacePhoto
from app.photos.schemas import Photo, PhotoSource, Subject
from app.search.places import PlaceResolver, plain
from app.search.providers.base import PlaceError, ProviderError

# How far a photo may be taken from the middle of the city, in kilometres.
CITY_KM = 40
# A sight for a day trip.
SIGHT_KM = 200
# A place without a photo is worth asking about again, because people add new ones.
TRY_AGAIN = timedelta(days=7)

log = logging.getLogger(__name__)


class PhotoFinder:
    def __init__(
        self,
        places: PlaceResolver,
        sources: Sequence[PhotoSource],
        sessions: async_sessionmaker[AsyncSession],
    ) -> None:
        """The first source that has the place wins."""
        self._places, self._sources, self._sessions = places, sources, sessions
        # Several cards ask about the same place at the same moment.
        self._running: dict[str, asyncio.Task[Photo | None]] = {}

    async def find(self, name: str, near: str | None = None) -> Photo | None:
        """`name` is a city as on a card, or a sight in English when `near` says which city it is
        by. None when nobody has a good photo or no source answers.
        """
        key = plain(f"{name} | {near}" if near else name)
        if key not in self._running:
            task = self._running[key] = asyncio.create_task(self._find(key, name, near))
            task.add_done_callback(lambda _: self._running.pop(key, None))
        # Somebody who closes the page must not take the photo from the others.
        return await asyncio.shield(self._running[key])

    async def _find(self, key: str, name: str, near: str | None) -> Photo | None:
        async with self._sessions() as session:
            saved = await session.scalar(select(PlacePhoto).where(PlacePhoto.key == key))
        if saved and saved.photo:
            return Photo.model_validate(saved.photo)
        if saved and datetime.now(UTC) - saved.checked_at < TRY_AGAIN:
            return None
        try:
            subject = await self._subject(name, near)
            photo = await self._ask(subject) if subject else None
        except ProviderError as error:
            log.warning("No photo of %s: %s", name, error)
            return None
        await self._save(key, photo)
        return photo

    async def _subject(self, name: str, near: str | None) -> Subject | None:
        try:
            place = await self._places.resolve(near or name)
        except PlaceError:
            return None
        if place.latitude is None or place.longitude is None:
            return None
        return Subject(
            name=name if near else place.name,
            country=place.country,
            latitude=place.latitude,
            longitude=place.longitude,
            radius_km=SIGHT_KM if near else CITY_KM,
        )

    async def _ask(self, subject: Subject) -> Photo | None:
        """Raises ProviderError when a source fails and no other has the photo, so that a short
        break is not remembered as a place without photos.
        """
        failure = None
        for source in self._sources:
            try:
                if photo := await source.find(subject):
                    return photo
            except ProviderError as error:
                failure = error
        if failure:
            raise failure
        return None

    async def _save(self, key: str, photo: Photo | None) -> None:
        values = {
            "photo": photo.model_dump(mode="json") if photo else None,
            "checked_at": datetime.now(UTC),
        }
        async with self._sessions() as session:
            await session.execute(
                insert(PlacePhoto)
                .values(key=key, **values)
                .on_conflict_do_update(index_elements=[PlacePhoto.key], set_=values)
            )
            await session.commit()
