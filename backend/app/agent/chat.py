"""Runs one turn of a conversation and turns the agent's state into what the screen shows."""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator, Iterable
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from langchain_core.messages import AIMessage, AIMessageChunk, AnyMessage, HumanMessage, ToolMessage
from langgraph.graph.state import CompiledStateGraph
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.context import AgentContext
from app.agent.state import TripBrief, brief_of
from app.models import Proposal, Trip
from app.search.airlines import AirlineLink, airline_links
from app.search.engine import SearchEngine
from app.search.providers.openfootball import Fixtures
from app.search.repository import load_offers
from app.search.schemas import FlightOffer, StayOffer

log = logging.getLogger(__name__)

BUSY = "Jeszcze odpowiadam na poprzednią wiadomość. Poczekaj chwilę."
BAD_KEY = "Klucz API do modelu AI jest nieprawidłowy. Sprawdź plik .env i uruchom serwer ponownie."
TRY_LATER = "Model AI chwilowo nie przyjmuje pytań: limit albo przeciążenie. Spróbuj za minutę."
FAILED = "Coś się zepsuło po mojej stronie. Spróbuj jeszcze raz."
# docker-compose.yml gives the server a little more time than this before stopping it by force.
FINISH_SECONDS = 90


class Variant(BaseModel):
    kind: Literal["cheapest", "sensible", "comfortable"]
    why: str
    flight: FlightOffer | None
    stay: StayOffer
    total_price: Decimal
    currency: str
    over_budget: Decimal | None = None
    airline_links: list[AirlineLink] = []


class ProposalView(BaseModel):
    id: uuid.UUID
    variants: list[Variant]
    airbnb_url: str | None
    warnings: list[str]
    created_at: datetime


class PlanItemView(BaseModel):
    hour: str | None
    what: str
    note: str | None
    place: str | None
    map_url: str | None


class PlanDayView(BaseModel):
    day: date
    title: str
    items: list[PlanItemView]


class PlanView(BaseModel):
    days: list[PlanDayView]


class Entry(BaseModel):
    role: Literal["user", "assistant", "proposal", "plan"]
    text: str = ""
    proposal: ProposalView | None = None
    plan: PlanView | None = None


class ChosenVariant(BaseModel):
    proposal_id: uuid.UUID
    kind: Literal["cheapest", "sensible", "comfortable"]


class ChatView(BaseModel):
    id: uuid.UUID
    brief: TripBrief
    missing: list[str]
    entries: list[Entry]
    chosen: ChosenVariant | None = None


class Event(BaseModel):
    """`view` replaces everything on the screen, `delta` adds letters to the current answer."""

    type: Literal["view", "delta", "status", "error"]
    text: str = ""
    view: ChatView | None = None


class ChatService:
    def __init__(
        self,
        agent: CompiledStateGraph[Any, AgentContext, Any, Any],
        engine: SearchEngine,
        fixtures: Fixtures,
        sessions: async_sessionmaker[AsyncSession],
    ) -> None:
        self._agent = agent
        self._engine = engine
        self._fixtures = fixtures
        self._sessions = sessions
        self._running: dict[uuid.UUID, asyncio.Task[None]] = {}

    async def view(self, conversation_id: uuid.UUID) -> ChatView:
        state = await self._agent.aget_state(_config(conversation_id))
        return await self._to_view(conversation_id, state.values)

    async def send(
        self, conversation_id: uuid.UUID, user_key: str, text: str
    ) -> AsyncIterator[Event]:
        if conversation_id in self._running:
            yield Event(type="error", text=BUSY)
            return
        events: asyncio.Queue[Event | None] = asyncio.Queue()
        # A separate task: closing the page must not cut a search in half and leave the
        # saved conversation with a question that has no answer.
        task = asyncio.create_task(self._run(conversation_id, user_key, text, events))
        self._running[conversation_id] = task
        task.add_done_callback(lambda _: self._running.pop(conversation_id, None))
        while (event := await events.get()) is not None:
            yield event

    async def close(self) -> None:
        """Lets the answers being written finish, so a restart does not cut them in half."""
        if running := list(self._running.values()):
            _, late = await asyncio.wait(running, timeout=FINISH_SECONDS)
            for task in late:
                task.cancel()
            await asyncio.gather(*late, return_exceptions=True)

    async def _run(
        self,
        conversation_id: uuid.UUID,
        user_key: str,
        text: str,
        events: asyncio.Queue[Event | None],
    ) -> None:
        context = AgentContext(
            self._engine, self._fixtures, self._sessions, conversation_id, user_key
        )
        config = _config(conversation_id)
        try:
            await self._close_open_calls(config)
            state = (await self._agent.aget_state(config)).values
            message = _user_message(text, brief_of(state))
            async for mode, data in self._agent.astream(
                {"messages": [message]},
                config,
                context=context,
                stream_mode=["values", "messages", "custom"],
            ):
                if mode == "values":
                    view = await self._to_view(conversation_id, data)
                    events.put_nowait(Event(type="view", view=view))
                elif mode == "custom":
                    events.put_nowait(Event(type="status", text=data["status"]))
                elif isinstance(data[0], AIMessageChunk) and data[0].text:
                    events.put_nowait(Event(type="delta", text=data[0].text))
        except Exception as error:
            log.exception("Conversation %s failed", conversation_id)
            events.put_nowait(Event(type="error", text=_explain(error)))
        finally:
            events.put_nowait(None)

    async def _close_open_calls(self, config: dict[str, Any]) -> None:
        """After a crash in the middle of a tool, providers reject the unanswered tool call."""
        messages = (await self._agent.aget_state(config)).values.get("messages", [])
        answered = {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}
        last = next((m for m in reversed(messages) if isinstance(m, AIMessage)), None)
        missing = [
            ToolMessage("Interrupted.", tool_call_id=call["id"], name=call["name"])
            for call in (last.tool_calls if last else [])
            if call["id"] not in answered
        ]
        if missing:
            await self._agent.aupdate_state(config, {"messages": missing}, as_node="tools")

    async def _to_view(self, conversation_id: uuid.UUID, state: dict[str, Any]) -> ChatView:
        messages: list[AnyMessage] = state.get("messages", [])
        proposals = await self._proposals(filter(None, map(_proposal_id, messages)))
        entries = []
        for message in messages:
            if isinstance(message, HumanMessage):
                entries.append(Entry(role="user", text=message.content[-1]["text"]))
            elif isinstance(message, AIMessage) and message.text.strip():
                entries.append(Entry(role="assistant", text=message.text.strip()))
            elif proposal := proposals.get(_proposal_id(message)):
                entries.append(Entry(role="proposal", proposal=proposal))
            elif plan := _artifact(message).get("plan"):
                entries.append(Entry(role="plan", plan=plan))
        brief = brief_of(state)
        async with self._sessions() as session:
            trip = await session.get(Trip, conversation_id)
        return ChatView(
            id=conversation_id,
            brief=brief,
            missing=brief.missing(),
            entries=entries,
            chosen=ChosenVariant(proposal_id=trip.proposal_id, kind=trip.kind) if trip else None,
        )

    async def _proposals(self, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID | None, ProposalView]:
        if not (wanted := list(ids)):
            return {}
        async with self._sessions() as session:
            rows = list(await session.scalars(select(Proposal).where(Proposal.id.in_(wanted))))
            offer_ids = {
                uuid.UUID(variant[key])
                for row in rows
                for variant in row.variants
                for key in ("flight_id", "stay_id")
                if variant[key]
            }
            offers = await load_offers(session, offer_ids)
        return {row.id: _proposal_view(row, offers) for row in rows}


def _config(conversation_id: uuid.UUID) -> dict[str, Any]:
    return {"configurable": {"thread_id": str(conversation_id)}}


def _user_message(text: str, brief: TripBrief) -> HumanMessage:
    note = brief.model_dump_json(exclude_defaults=True)
    context = f"<context>Today is {date.today():%A, %Y-%m-%d}. Trip note: {note}</context>"
    return HumanMessage([{"type": "text", "text": context}, {"type": "text", "text": text}])


def _artifact(message: AnyMessage) -> dict[str, Any]:
    """What a tool prepared for the screen."""
    return (message.artifact if isinstance(message, ToolMessage) else None) or {}


def _proposal_id(message: AnyMessage) -> uuid.UUID | None:
    saved = _artifact(message).get("proposal_id")
    return uuid.UUID(saved) if saved else None


def _proposal_view(row: Proposal, offers: dict[uuid.UUID, FlightOffer | StayOffer]) -> ProposalView:
    variants = []
    brief = TripBrief.model_validate(row.brief)
    budget = brief.total_budget()
    for saved in row.variants:
        flight = offers[uuid.UUID(saved["flight_id"])] if saved["flight_id"] else None
        stay = offers[uuid.UUID(saved["stay_id"])]
        total = stay.total_price + (flight.total_price if flight else 0)
        variants.append(
            Variant(
                kind=saved["kind"],
                why=saved["why"],
                flight=flight,
                stay=stay,
                total_price=total,
                currency=stay.currency,
                over_budget=total - budget if budget and total > budget else None,
                airline_links=airline_links(flight, brief.adults or 1, brief.children_ages)
                if flight
                else [],
            )
        )
    return ProposalView(
        id=row.id,
        variants=variants,
        airbnb_url=row.airbnb_url,
        warnings=row.warnings,
        created_at=row.created_at,
    )


def _explain(error: Exception) -> str:
    status = getattr(error, "status_code", None) or getattr(error, "code", None)
    if status in (401, 403):
        return BAD_KEY
    if status in (429, 503, 529):
        return TRY_LATER
    return FAILED
