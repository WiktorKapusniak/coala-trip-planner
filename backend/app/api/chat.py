import uuid
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.sse import EventSourceResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.chat import ChatService, ChatView, Event
from app.agent.costs import STAND_IN, spent_this_month
from app.agent.plan_tools import Kind
from app.config import settings
from app.db import get_session
from app.models import Conversation

router = APIRouter(prefix="/api")


def get_chat(request: Request) -> ChatService:
    return request.app.state.chat


def get_user_key() -> str:
    """Everyone is the same person until accounts arrive in stage 3."""
    return "local"


Chat = Annotated[ChatService, Depends(get_chat)]
Session = Annotated[AsyncSession, Depends(get_session)]
UserKey = Annotated[str, Depends(get_user_key)]


async def own_conversation(
    conversation_id: uuid.UUID, session: Session, user_key: UserKey
) -> uuid.UUID:
    conversation = await session.get(Conversation, conversation_id)
    if conversation is None or conversation.user_key != user_key:
        raise HTTPException(404, "Conversation not found")
    return conversation.id


ConversationId = Annotated[uuid.UUID, Depends(own_conversation)]


class NewMessage(BaseModel):
    text: str = Field(min_length=1, max_length=4000, pattern=r"\S")
    # Filled by the buttons on the cards.
    choice: Kind | None = None
    destination: str | None = Field(None, max_length=100)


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


@router.post("/conversations", status_code=201)
async def start_conversation(chat: Chat, session: Session, user_key: UserKey) -> ChatView:
    conversation = Conversation(id=uuid.uuid4(), user_key=user_key)
    session.add(conversation)
    await session.commit()
    return await chat.view(conversation.id)


@router.get("/conversations/{conversation_id}")
async def read_conversation(conversation_id: ConversationId, chat: Chat) -> ChatView:
    return await chat.view(conversation_id)


@router.post("/conversations/{conversation_id}/messages", response_class=EventSourceResponse)
async def send_message(
    conversation_id: ConversationId, message: NewMessage, chat: Chat, user_key: UserKey
) -> AsyncIterator[Event]:
    text = message.text.strip()
    async for event in chat.send(
        conversation_id, user_key, text, message.choice, message.destination
    ):
        yield event


@router.post("/conversations/{conversation_id}/retry", response_class=EventSourceResponse)
async def retry_answer(
    conversation_id: ConversationId, chat: Chat, user_key: UserKey
) -> AsyncIterator[Event]:
    async for event in chat.retry(conversation_id, user_key):
        yield event
