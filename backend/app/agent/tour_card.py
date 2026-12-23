"""A tour as the screen, the plan and the PDF show it."""

import uuid
from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Self

from pydantic import BaseModel

from app.agent.state import TripBrief
from app.search.schemas import TourOffer

GOOD_RATING = 4.0
MIN_REVIEWS = 10


class TourCard(BaseModel):
    number: str
    offer_id: uuid.UUID
    # In Polish, from the model. `title` is the name on the page of the seller.
    name: str
    why: str = ""
    extra: str | None = None
    title: str
    days: int
    minutes: int | None
    start: date | None = None
    price_per_person: Decimal
    total_price: Decimal
    currency: str
    private: bool
    rating: float | None
    reviews: int | None
    excluded: list[str]
    meeting_point: str | None
    pickup: bool
    free_cancellation: bool
    warnings: list[str]
    image_url: str | None
    seller: str
    url: str
    checked_at: datetime

    @classmethod
    def of(cls, offer: TourOffer, number: str, **more: Any) -> Self:
        """`more` holds the words of the model and, for a longer tour, the first day."""
        start = more.get("start")
        total = offer.total_on(start) if start else offer.total_price
        same = offer.model_dump(include=set(cls.model_fields) - {"total_price"})
        return cls.model_validate(
            same
            | {
                "number": number,
                "offer_id": offer.id,
                "name": offer.name,
                "title": offer.name,
                "total_price": total,
                "price_per_person": total / offer.people,
                "warnings": _warnings(offer),
            }
            | more
        )


def _warnings(offer: TourOffer) -> list[str]:
    """Facts that must not depend on the model remembering to mention them."""
    found = []
    if not offer.reviews:
        found.append("Nikt jeszcze nie ocenił tej wycieczki")
    elif offer.reviews < MIN_REVIEWS:
        found.append(f"Mało opinii: {offer.reviews}")
    if offer.rating and offer.rating < GOOD_RATING:
        found.append("Niska ocena jak na wycieczkę")
    if offer.starts_elsewhere:
        found.append(f"Sprzedawca podaje inne miasto: {offer.starts_in}. Sprawdź miejsce startu")
    if offer.private and offer.people > 1:
        found.append("Prywatna: cena może być za całą grupę, a liczę ją od osoby")
    return found


def outings_of(state: dict[str, Any]) -> list[TourCard]:
    """The day tours the user added to the trip."""
    known = state.get("tours") or {}
    return [TourCard.model_validate(known[number]) for number in state.get("outings") or []]


def forget_tours(before: TripBrief, after: TripBrief) -> dict[str, Any]:
    """Tours were found for one place, those days and that group. For others they are useless."""
    same = before.group_and_dates() == after.group_and_dates()
    return {} if same else {"tours": {}, "outings": []}


def cost_of(cards: Iterable[TourCard]) -> Decimal:
    return sum((card.total_price for card in cards), Decimal())
