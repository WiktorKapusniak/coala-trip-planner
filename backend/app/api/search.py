import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.search.engine import SearchEngine
from app.search.repository import load_offer, save_search
from app.search.schemas import (
    FlightOffer,
    FlightQuery,
    FlightResults,
    StayOffer,
    StayQuery,
    StayResults,
    TripQuery,
    TripResults,
)

router = APIRouter(prefix="/api")


def get_engine(request: Request) -> SearchEngine:
    return request.app.state.search_engine


Engine = Annotated[SearchEngine, Depends(get_engine)]
Session = Annotated[AsyncSession, Depends(get_session)]


@router.post("/search/flights")
async def search_flights(query: FlightQuery, engine: Engine, session: Session) -> FlightResults:
    results = await engine.flights(query)
    results.search_id = await save_search(
        session, "flights", query, results.offers, results.warnings
    )
    return results


@router.post("/search/stays")
async def search_stays(query: StayQuery, engine: Engine, session: Session) -> StayResults:
    results = await engine.stays(query)
    results.search_id = await save_search(session, "stays", query, results.offers, results.warnings)
    return results


@router.post("/search/trips")
async def search_trips(query: TripQuery, engine: Engine, session: Session) -> TripResults:
    results = await engine.trips(query)
    offers = [offer for option in results.options for offer in (option.flight, option.stay)]
    results.search_id = await save_search(session, "trips", query, offers, results.warnings)
    return results


@router.get("/offers/{offer_id}")
async def get_offer(offer_id: uuid.UUID, session: Session) -> FlightOffer | StayOffer:
    details = await load_offer(session, offer_id)
    if details is None:
        raise HTTPException(404, "Offer not found")
    model = FlightOffer if details["kind"] == "flight" else StayOffer
    return model.model_validate(details)
