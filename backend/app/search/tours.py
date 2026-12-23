"""Finds tours and activities. Day tours come from Viator, longer ones also from TourRadar."""

import asyncio
import re
from collections.abc import Awaitable, Callable
from difflib import SequenceMatcher

from app.search.cache import TimedCache
from app.search.places import PlaceResolver, plain
from app.search.providers.base import PlaceError, ProviderError
from app.search.providers.tourradar import TourRadarTours
from app.search.providers.viator import ViatorTours
from app.search.schemas import TourOffer, TourQuery, TourResults

# The model reads all of these, and every line costs tokens in each later question.
MAX_TOURS = 8
KEEP_SECONDS = 3600
START = re.compile(r"\b[Ff]rom ((?:[A-ZÀ-Ž][\w'-]+ ?)+)")


class TourSearch:
    def __init__(
        self, places: PlaceResolver, viator: ViatorTours, tourradar: TourRadarTours
    ) -> None:
        self._places, self._viator, self._tourradar = places, viator, tourradar
        self._answers = TimedCache(KEEP_SECONDS)

    async def search(self, query: TourQuery) -> TourResults:
        """One source may fail: the other tours are still worth showing."""
        key = query.model_dump_json()
        if saved := self._answers.get(key):
            return saved[1]
        place = await self._places.resolve(query.destination)
        if place.country is None:
            raise PlaceError("Do szukania wycieczek potrzebna jest nazwa miasta, nie kod lotniska")
        sources = [self._from_viator(query, place.name)]
        if query.max_days > 1:
            sources.append(self._from_tourradar(query, place.name))
        answers = await asyncio.gather(*sources, return_exceptions=True)
        found: list[list[TourOffer]] = []
        warnings: list[str] = []
        for answer in answers:
            if isinstance(answer, ProviderError):
                warnings.append(str(answer))
            elif isinstance(answer, BaseException):
                raise answer
            else:
                found.append(answer)
        if not found:
            raise ProviderError("; ".join(warnings))
        youngest = min(query.children_ages, default=None)
        offers = [
            offer
            for offer in _in_turns(found)
            if youngest is None or offer.min_age is None or offer.min_age <= youngest
        ]
        results = TourResults(offers=offers[:MAX_TOURS], warnings=warnings)
        if not warnings:
            self._answers.put(key, results)
        return results

    async def _from_viator(self, query: TourQuery, city: str) -> list[TourOffer]:
        offers = await self._viator.search(query, city)
        here = [o.model_copy(update={"starts_in": city}) for o in offers if starts_here(o, city)]
        # A longer tour replaces nights, so it has to leave from the city where they sleep.
        others = [
            o.model_copy(update={"starts_elsewhere": True})
            for o in offers
            if o.days == 1 and not starts_here(o, city)
        ]
        return await _with_details([*here, *others][:MAX_TOURS], self._viator.details)

    async def _from_tourradar(self, query: TourQuery, city: str) -> list[TourOffer]:
        offers = await self._tourradar.search(query, city)
        return await _with_details(
            offers[: MAX_TOURS // 2], lambda offer: self._tourradar.details(offer, query)
        )


def starts_here(offer: TourOffer, city: str) -> bool:
    """ "Pompeii Day Trip from Rome" is listed under Pompeii, but its name says Rome."""
    if said := START.search(offer.name):
        return _same_city(said[1], city)
    return _same_city(offer.starts_in or "", city) or plain(city) in plain(offer.name)


def _same_city(name: str, city: str) -> bool:
    """Marrakech and Marrakesh are one city."""
    name, city = plain(name), plain(city)
    return name.startswith(city) or SequenceMatcher(None, name, city).ratio() > 0.8


async def _with_details(
    offers: list[TourOffer], ask: Callable[[TourOffer], Awaitable[TourOffer]]
) -> list[TourOffer]:
    """Leaves out tours without details: nobody could tell what their price covers."""
    answers = await asyncio.gather(*map(ask, offers), return_exceptions=True)
    for answer in answers:
        if isinstance(answer, BaseException) and not isinstance(answer, ProviderError):
            raise answer
    good = [a for a in answers if isinstance(a, TourOffer)]
    if offers and not good:
        raise next(a for a in answers if isinstance(a, ProviderError))
    return good


def _in_turns(lists: list[list[TourOffer]]) -> list[TourOffer]:
    """The best of each source first: A1, B1, A2, B2."""
    longest = max(map(len, lists), default=0)
    return [offers[i] for i in range(longest) for offers in lists if i < len(offers)]
