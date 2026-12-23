import uuid
from collections.abc import Iterable

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Offer, SearchRun
from app.search.schemas import FlightOffer, StayOffer


async def save_search(
    session: AsyncSession,
    kind: str,
    query: BaseModel,
    offers: Iterable[FlightOffer | StayOffer],
    warnings: list[str],
) -> uuid.UUID:
    run = SearchRun(id=uuid.uuid4(), kind=kind, query=query.model_dump(mode="json"))
    run.warnings = warnings
    unique = {offer.id: offer for offer in offers}
    session.add(run)
    session.add_all(
        Offer(
            id=offer.id,
            search_id=run.id,
            kind=offer.kind,
            provider=offer.provider,
            total_price=offer.total_price,
            currency=offer.currency,
            url=offer.url,
            details=offer.model_dump(mode="json"),
            checked_at=offer.checked_at,
        )
        for offer in unique.values()
    )
    await session.commit()
    return run.id


async def load_offer(session: AsyncSession, offer_id: uuid.UUID) -> dict | None:
    offer = await session.get(Offer, offer_id)
    return offer.details if offer else None
