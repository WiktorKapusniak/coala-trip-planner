from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.auth import get_person
from app.photos.finder import PhotoFinder
from app.photos.schemas import Photo

router = APIRouter(prefix="/api", dependencies=[Depends(get_person)])


def get_finder(request: Request) -> PhotoFinder:
    return request.app.state.photos


Name = Annotated[str, Query(min_length=2, max_length=100)]


@router.get("/photos")
async def find_photo(
    place: Name,
    finder: Annotated[PhotoFinder, Depends(get_finder)],
    near: Annotated[str | None, Query(min_length=2, max_length=100)] = None,
) -> Photo | None:
    """A photo of a city, or of a sight `near` a city. null when there is no good one.

    An error means that it is worth asking again: the free sources limit questions in a minute.
    """
    return await finder.find(place, near)
