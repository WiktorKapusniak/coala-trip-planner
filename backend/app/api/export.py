import asyncio
import re

from fastapi import APIRouter, Depends, HTTPException, Response

from app.agent.chat import ChatView, PlanView, Variant
from app.agent.state import TripBrief
from app.api.chat import Chat, ConversationId, Session
from app.auth import get_person
from app.models import Trip
from app.pdf.render import render_trip, travel_dates
from app.search.places import plain

router = APIRouter(prefix="/api", dependencies=[Depends(get_person)])

NOT_CHOSEN = "Najpierw wybierz wariant podróży."


@router.get(
    "/conversations/{conversation_id}/pdf",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}, 409: {"description": NOT_CHOSEN}},
)
async def download_pdf(conversation_id: ConversationId, chat: Chat, session: Session) -> Response:
    """The chosen variant and the plan of the days. No model is asked, so it costs nothing."""
    view = await chat.view(conversation_id)
    variant = _chosen(view)
    if variant is None:
        raise HTTPException(409, NOT_CHOSEN)
    # From the database, not from the chat, which still shows plans made for an older choice.
    trip = await session.get_one(Trip, conversation_id)
    plan = PlanView.model_validate(trip.plan) if trip.plan else None
    # In a thread, so that other people's answers do not wait for the page to be drawn.
    pdf = await asyncio.to_thread(render_trip, view.brief, variant, plan, view.outings)
    start, _ = travel_dates(variant)
    place = re.sub(r"[^a-z0-9]+", "-", plain(_place(view.brief))).strip("-")
    name = f"coala-{place or 'podroz'}-{start}.pdf"
    return Response(
        pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "private, no-store",
        },
    )


def _place(brief: TripBrief) -> str:
    """ "Kopenhaga Oslo Bergen" for a route, for the name of the file."""
    if brief.route:
        return " ".join(stop.city.split(",")[0] for stop in brief.route)
    return brief.destination or ""


def _chosen(view: ChatView) -> Variant | None:
    if view.chosen is None:
        return None
    variants = (
        variant
        for entry in view.entries
        if entry.proposal and entry.proposal.id == view.chosen.proposal_id
        for variant in entry.proposal.variants
    )
    return next((v for v in variants if v.kind == view.chosen.kind), None)
