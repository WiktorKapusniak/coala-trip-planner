import uuid
from collections.abc import AsyncIterator
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.sse import EventSourceResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.chat import BUSY, Busy, ChatService, ChatView, Event, NoteEdit, NoteNotChanged
from app.agent.costs import STAND_IN, spent_this_month
from app.agent.plan_tools import Kind
from app.agent.state import TripBrief, main_place
from app.auth import CurrentPerson, get_person
from app.config import settings
from app.db import get_session
from app.models import Conversation, Proposal, Trip

router = APIRouter(prefix="/api", dependencies=[Depends(get_person)])


def get_chat(request: Request) -> ChatService:
    return request.app.state.chat


def get_user_key(person: CurrentPerson) -> str:
    return person.key


Chat = Annotated[ChatService, Depends(get_chat)]
Session = Annotated[AsyncSession, Depends(get_session)]
UserKey = Annotated[str, Depends(get_user_key)]


async def own_conversation(
    conversation_id: uuid.UUID, session: Session, user_key: UserKey
) -> uuid.UUID:
    conversation = await session.get(Conversation, conversation_id)
    # The same answer for both, so nobody learns that somebody else's trip exists.
    if conversation is None or conversation.user_key != user_key:
        raise HTTPException(404, "Conversation not found")
    return conversation.id


ConversationId = Annotated[uuid.UUID, Depends(own_conversation)]


def send_at_once(response: Response) -> None:
    """The website compresses what it passes on, and would hold an answer back until it is whole."""
    response.headers["Cache-Control"] = "no-transform"


class NewMessage(BaseModel):
    text: str = Field(min_length=1, max_length=4000, pattern=r"\S")
    # Filled by the buttons on the cards.
    choice: Kind | None = None
    destination: str | None = Field(None, max_length=100)
    tour: str | None = Field(None, pattern=r"^T\d+$")
    drop_tour: str | None = Field(None, pattern=r"^T\d+$")
    route: str | None = Field(None, pattern=r"^R\d+$")
    saving: str | None = Field(None, pattern=r"^C\d+$")


class AiStatus(BaseModel):
    model: str
    stand_in: bool
    spent_usd: Decimal
    limit_usd: float


@router.get("/ai")
async def ai_status(request: Request, session: Session, user_key: UserKey) -> AiStatus:
    model = request.app.state.model_name
    return AiStatus(
        model=model,
        stand_in=model == STAND_IN,
        spent_usd=await spent_this_month(session, user_key),
        limit_usd=settings.monthly_limit_per_user_usd,
    )


class TripSummary(BaseModel):
    """One line on the list of trips. Place and dates come from the chosen variant or the
    newest cards."""

    id: uuid.UUID
    title: str | None
    updated_at: datetime
    destination: str | None = None
    # Every stop, when the trip has more than one.
    route: list[str] = []
    departure_date: date | None = None
    return_date: date | None = None
    people: int | None = None
    chosen: bool


async def note_activity(
    session: AsyncSession, conversation_id: uuid.UUID, text: str | None = None
) -> None:
    """Moves the trip to the top of the list. The first message becomes its title."""
    changes = {"updated_at": func.now()}
    if text:
        changes["title"] = func.coalesce(Conversation.title, text[:120])
    await session.execute(
        update(Conversation).where(Conversation.id == conversation_id).values(changes)
    )
    await session.commit()


@router.get("/conversations")
async def list_conversations(session: Session, user_key: UserKey, chat: Chat) -> list[TripSummary]:
    newest_brief = (
        select(Proposal.brief)
        .where(Proposal.conversation_id == Conversation.id)
        .order_by(Proposal.created_at.desc())
        .limit(1)
        .scalar_subquery()
    )
    rows = (
        await session.execute(
            select(Conversation, newest_brief, Trip)
            .outerjoin(Trip, Trip.conversation_id == Conversation.id)
            .where(Conversation.user_key == user_key)
            .order_by(Conversation.updated_at.desc())
            .limit(100)
        )
    ).all()
    valid = await chat.with_valid_choice([trip for _, _, trip in rows if trip])
    summaries = []
    for conversation, saved, _ in rows:
        # A choice settles loose dates, and only the note knows them. The cards were made before.
        brief = valid.get(conversation.id) or TripBrief.model_validate(saved or {})
        summaries.append(
            TripSummary(
                id=conversation.id,
                title=conversation.title,
                updated_at=conversation.updated_at,
                destination=main_place(brief),
                route=[stop.city for stop in brief.route],
                departure_date=brief.departure_date,
                return_date=brief.return_date,
                people=brief.adults and brief.adults + len(brief.children_ages),
                chosen=conversation.id in valid,
            )
        )
    return summaries


@router.post("/conversations", status_code=201)
async def start_conversation(chat: Chat, session: Session, user_key: UserKey) -> ChatView:
    conversation = Conversation(id=uuid.uuid4(), user_key=user_key)
    session.add(conversation)
    await session.commit()
    return await chat.view(conversation.id)


@router.get("/conversations/{conversation_id}")
async def read_conversation(conversation_id: ConversationId, chat: Chat) -> ChatView:
    return await chat.view(conversation_id)


@router.patch("/conversations/{conversation_id}/note")
async def edit_note(
    conversation_id: ConversationId, edit: NoteEdit, chat: Chat, user_key: UserKey
) -> ChatView:
    """Changes the trip note without the language model, but not while it is answering."""
    try:
        return await chat.edit_note(conversation_id, user_key, edit)
    except Busy as error:
        raise HTTPException(409, BUSY) from error
    except NoteNotChanged as error:
        raise HTTPException(422, str(error)) from error


@router.post(
    "/conversations/{conversation_id}/messages",
    response_class=EventSourceResponse,
    dependencies=[Depends(send_at_once)],
)
async def send_message(
    conversation_id: ConversationId,
    message: NewMessage,
    chat: Chat,
    session: Session,
    user_key: UserKey,
) -> AsyncIterator[Event]:
    text = message.text.strip()
    await note_activity(session, conversation_id, text)
    async for event in chat.send(
        conversation_id,
        user_key,
        text,
        message.choice,
        message.destination,
        message.tour,
        message.drop_tour,
        message.route,
        message.saving,
    ):
        yield event


@router.post(
    "/conversations/{conversation_id}/retry",
    response_class=EventSourceResponse,
    dependencies=[Depends(send_at_once)],
)
async def retry_answer(
    conversation_id: ConversationId, chat: Chat, session: Session, user_key: UserKey
) -> AsyncIterator[Event]:
    await note_activity(session, conversation_id)
    async for event in chat.retry(conversation_id, user_key):
        yield event
