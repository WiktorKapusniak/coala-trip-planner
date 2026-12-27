import uuid
from collections.abc import Iterable

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Offer, SearchRun
from app.search.schemas import (
    FlightOffer,
    HireOffer,
    RideOffer,
    RoadOffer,
    StayOffer,
    TourOffer,
)

AnyOffer = FlightOffer | StayOffer | TourOffer | RideOffer | RoadOffer | HireOffer


async def save_search(
    session: AsyncSession,
    kind: str,
    query: BaseModel,
    offers: Iterable[AnyOffer],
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


async def load_offers(session: AsyncSession, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, AnyOffer]:
    rows = await session.scalars(select(Offer).where(Offer.id.in_(set(ids))))
    return {row.id: _read(row) for row in rows}


async def load_searches(session: AsyncSession, ids: Iterable[uuid.UUID]) -> list[AnyOffer]:
    """All offers of these searches, the cheapest first."""
    wanted = select(Offer).where(Offer.search_id.in_(set(ids))).order_by(Offer.total_price)
    return [_read(row) for row in await session.scalars(wanted)]


def _read(row: Offer) -> AnyOffer:
    models = {
        "flight": FlightOffer,
        "stay": StayOffer,
        "tour": TourOffer,
        "ride": RideOffer,
        "road": RoadOffer,
        "hire": HireOffer,
    }
    return models[row.kind].model_validate(row.details)
