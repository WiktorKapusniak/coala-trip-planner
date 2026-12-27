"""Runs one turn of a conversation and turns the agent's state into what the screen shows."""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Self

from langchain_core.messages import AIMessage, AIMessageChunk, AnyMessage, HumanMessage, ToolMessage
from langgraph.graph.state import CompiledStateGraph
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.answers import Letters, split_answers
from app.agent.compare import cautions, gains
from app.agent.context import AgentContext
from app.agent.explorer import Idea
from app.agent.failures import explain
from app.agent.finder import Pair, offer_ids, same_unpriced
from app.agent.idea_tools import latest_idea, with_destination
from app.agent.plan_tools import Kind, chosen_cost, cost_of_trip, is_outdated, save_choice
from app.agent.profile import load_profile
from app.agent.route_tools import RouteCard, saved_route, with_route
from app.agent.savings import Savings, with_saving
from app.agent.savings_tools import pressed_saving
from app.agent.state import (
    Age,
    BriefChanges,
    Camper,
    Car,
    HiredCar,
    Near,
    Rating,
    Stop,
    Transport,
    TripBrief,
    brief_of,
)
from app.agent.tools import out_of_date
from app.agent.tour_card import TourCard, cost_of, forget_tours, outings_of
from app.agent.tour_tools import add_to_trip, remove_from_trip
from app.models import Proposal, Trip
from app.search.airlines import AirlineLink, airline_links
from app.search.compare import OtherPrice, other_prices
from app.search.engine import SearchEngine
from app.search.providers.base import ProviderError
from app.search.providers.openfootball import Fixtures
from app.search.repository import AnyOffer, load_offers
from app.search.schemas import (
    FlightOffer,
    HireOffer,
    PlaceName,
    RideMode,
    RideOffer,
    RoadOffer,
    StayOffer,
)

log = logging.getLogger(__name__)

BUSY = "Jeszcze odpowiadam na poprzednią wiadomość. Poczekaj chwilę."
RETRY_FIRST = "Ostatnia odpowiedź jest przerwana. Najpierw naciśnij „Spróbuj ponownie”."
WRONG_NOTE = "Tak się nie da. Sprawdź daty i liczbę osób."
NOTHING_TO_RETRY = "Ta rozmowa nie ma przerwanej odpowiedzi. Napisz, co dalej."
OLD_SAVING = "The note is not the one this change was priced for. Say so and offer to check again."
# What the screen gets ready for while a tool works. The other tools change nothing on it,
# and while find_savings works the cards that are too dear stay in sight.
STAGES = {
    "check_destinations": "ideas",
    "show_destinations": "ideas",
    "propose_routes": "routes",
    "search_offers": "proposal",
    "propose_trip": "proposal",
    "search_tours": "tours",
    "show_tours": "tours",
    "save_day_plan": "plan",
}
# docker-compose.yml gives the server a little more time than this before stopping it by force.
FINISH_SECONDS = 90


class Variant(BaseModel):
    kind: Kind
    why: str
    flight: FlightOffer | None
    stay: StayOffer
    # Only when a tour of a few days cuts the stay in two.
    after: StayOffer | None = None
    tour: TourCard | None = None
    # Only on a route: the stays at the next stops and the way to each of them.
    more: list[StayOffer] = []
    rides: list[RideOffer] = []
    # Only by car, the same in every variant: from home and back, or in a hired one between stops.
    road: RoadOffer | None = None
    hire: HireOffer | None = None
    total_price: Decimal
    currency: str
    over_budget: Decimal | None = None
    # What the variant costs more than the cheapest one, and what is better in it. Nothing when the
    # two leave out different rides, because then the sums say little.
    extra_price: Decimal | None = None
    gains: list[str] = []
    # What the user should know before choosing: an early flight, few reviews.
    cautions: list[str] = []
    airline_links: list[AirlineLink] = []
    # The flights of this variant at the other sites, always with Google Flights.
    other_prices: list[OtherPrice] = []


class ProposalView(BaseModel):
    id: uuid.UUID
    # Older cards stay on the screen after the user moves on to another city.
    destination: str | None
    route: list[Stop] = []
    variants: list[Variant]
    airbnb_url: str | None
    warnings: list[str]
    checked_at: datetime


class PlanItemView(BaseModel):
    hour: str | None
    what: str
    note: str | None
    place: str | None
    map_url: str | None
    # How they move to the next stop of a route, when the item is about that.
    ride: RideMode | None = None


class PlanDayView(BaseModel):
    day: date
    title: str
    # Its photo stands above the day. Missing in older plans and on days of a longer tour.
    sight: str | None = None
    # Only on a route: where they sleep that day.
    town: str | None = None
    items: list[PlanItemView]


class PlanView(BaseModel):
    days: list[PlanDayView]


class IdeaCard(Idea):
    why: str
    over_budget: bool


class IdeasView(BaseModel):
    people: int
    cards: list[IdeaCard]


class RoutesView(BaseModel):
    people: int
    cards: list[RouteCard]


class ToursView(BaseModel):
    cards: list[TourCard]


class Entry(BaseModel):
    role: Literal["user", "assistant", "ideas", "routes", "proposal", "savings", "tours", "plan"]
    text: str = ""
    ideas: IdeasView | None = None
    routes: RoutesView | None = None
    proposal: ProposalView | None = None
    savings: Savings | None = None
    tours: ToursView | None = None
    plan: PlanView | None = None


class ChosenVariant(BaseModel):
    proposal_id: uuid.UUID
    kind: Kind
    # A new choice clears the plan, but the chat still shows the old one.
    has_plan: bool
    # The variant and the day tours together.
    total_price: Decimal
    over_budget: Decimal | None = None


class Outings(BaseModel):
    """The day tours the user added to the trip."""

    cards: list[TourCard] = []
    total_price: Decimal = Decimal()


class ChatView(BaseModel):
    id: uuid.UUID
    brief: TripBrief
    missing: list[str]
    entries: list[Entry]
    chosen: ChosenVariant | None = None
    outings: Outings = Outings()
    can_retry: bool = False
    # Ready answers to the last question of the agent.
    answers: list[str] = []
    # The note is complete, but there are no offers for it: it was changed by hand, for example.
    search_needed: bool = False


class NoteEdit(BaseModel):
    """What the user may change in the note without writing. A field left out keeps its value."""

    model_config = ConfigDict(extra="forbid")

    transport: Transport | None = None
    car: Car | None = None
    camper: Camper | None = None
    hired_car: HiredCar | None = None
    origins: Annotated[list[PlaceName], Field(min_length=1, max_length=3)] | None = None
    destination: PlaceName | None = None
    route: Annotated[list[Stop], Field(max_length=8)] | None = None
    departure_date: date | None = None
    return_date: date | None = None
    adults: int | None = None
    children_ages: list[Age] | None = None
    rooms: int | None = None
    cabin_bags: int | None = None
    checked_bags: int | None = None
    max_stops: int | None = None
    min_rating: Rating | None = None
    min_stars: int | None = None
    near: list[Near] | None = None
    budget: int | None = None
    budget_per_person: bool | None = None
    forget: list[Literal["max_stops", "min_rating", "min_stars", "budget"]] = []

    @model_validator(mode="after")
    def check(self) -> Self:
        if (self.departure_date is None) != (self.return_date is None):
            raise ValueError("give both dates")
        if self.departure_date and self.return_date <= self.departure_date:
            raise ValueError("return_date must be after departure_date")
        self.changes()
        return self

    def changes(self) -> BriefChanges:
        """The limits of each field are there, so they are checked once and in one place."""
        return BriefChanges.model_validate(self.model_dump(exclude_none=True))

    def apply(self, brief: TripBrief) -> TripBrief:
        if self.departure_date:
            # The user picked the days on the screen, so the loose time from before is gone.
            brief = brief.model_copy(update={"period": None, "nights": None})
        return brief.updated(self.changes())


class Event(BaseModel):
    """`view` replaces everything on the screen, `delta` adds letters to the current answer.

    `status` says what is going on and drops the letters of an unfinished answer. `stage` says
    which cards are being made, so their place on the screen can show it.
    """

    type: Literal["view", "delta", "status", "stage", "error"]
    text: str = ""
    view: ChatView | None = None
    can_retry: bool = False


class NothingToRetry(Exception):
    pass


class NoteNotChanged(Exception):
    """The message is in Polish, for the screen."""


class Busy(Exception):
    pass


# Prepares the input of one turn. None means going on from the last saved step.
Prepare = Callable[[AgentContext, dict[str, Any]], Awaitable[dict[str, Any] | None]]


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
        view = await self._to_view(conversation_id, state.values)
        view.can_retry = bool(state.next) and conversation_id not in self._running
        return view

    async def with_valid_choice(self, trips: Iterable[Trip]) -> dict[uuid.UUID, TripBrief]:
        """The trip notes of conversations whose choice still fits them. The note is only in the
        memory of the agent, so this reads one saved state for each trip."""
        trips = list(trips)
        states = await asyncio.gather(
            *(self._agent.aget_state(_config(trip.conversation_id)) for trip in trips)
        )
        async with self._sessions() as session:
            wanted = Proposal.id.in_([trip.proposal_id for trip in trips])
            rows = await session.scalars(select(Proposal).where(wanted))
            proposals = {row.id: row for row in rows}
        notes = [brief_of(state.values) for state in states]
        return {
            trip.conversation_id: note
            for trip, note in zip(trips, notes, strict=True)
            if not is_outdated(proposals[trip.proposal_id], note, trip.kind)
        }

    async def send(
        self,
        conversation_id: uuid.UUID,
        user_key: str,
        text: str,
        choice: Kind | None = None,
        destination: str | None = None,
        tour: str | None = None,
        drop_tour: str | None = None,
        route: str | None = None,
        saving: str | None = None,
    ) -> AsyncIterator[Event]:
        """Answers a message. The other arguments come from the buttons on the cards."""

        async def prepare(context: AgentContext, config: dict[str, Any]) -> dict[str, Any]:
            await self._close_open_calls(config)
            state = (await self._agent.aget_state(config)).values
            brief = brief_of(state)
            if choice:
                saved, brief = await save_choice(context, brief, choice)
                saved += "\nIt is done, so do not call choose_variant."
                return {
                    "messages": [_user_message(text, brief, saved, outings_of(state))],
                    "brief": brief.model_dump(mode="json"),
                    "chosen": True,
                }
            if destination and (idea := latest_idea(state, destination)):
                before, brief = brief, with_destination(brief, idea)
                message = _user_message(text, brief, _next_step(brief))
                return {
                    "messages": [message],
                    "brief": brief.model_dump(mode="json"),
                    "found": {},
                    **forget_tours(before, brief),
                    "chosen": False,
                }
            if route and (card := saved_route(state, route)):
                before, brief = brief, with_route(brief, card)
                message = _user_message(text, brief, _next_step(brief, "route"))
                return {
                    "messages": [message],
                    "brief": brief.model_dump(mode="json"),
                    "found": {},
                    **forget_tours(before, brief),
                    "chosen": False,
                }
            if saving:
                if (change := pressed_saving(state, saving)) is None:
                    return {"messages": [_user_message(text, brief, OLD_SAVING)]}
                before, brief = brief, with_saving(brief, change)
                message = _user_message(text, brief, _next_step(brief, "change"))
                update = out_of_date(state, before, brief)
                return {
                    **update,
                    "messages": [message],
                    "brief": brief.model_dump(mode="json"),
                }
            if tour or drop_tour:
                if tour:
                    cost = await chosen_cost(context, brief)
                    done, update = add_to_trip(state, tour, cost)
                else:
                    done, update = remove_from_trip(state, drop_tour)
                brief = brief_of(state | update)
                added = outings_of(state | update)
                return {"messages": [_user_message(text, brief, done, added)], **update}
            if not state.get("messages"):
                async with self._sessions() as session:
                    known = await load_profile(session, user_key)
                # The note is not empty when the user filled it in before writing anything.
                brief = brief if state else known.note()
                message = _user_message(text, brief, known=known.for_model())
                return {"messages": [message], "brief": brief.model_dump(mode="json")}
            return {"messages": [_user_message(text, brief, outings=outings_of(state))]}

        async for event in self._answer(conversation_id, user_key, prepare):
            yield event

    async def edit_note(
        self, conversation_id: uuid.UUID, user_key: str, edit: NoteEdit
    ) -> ChatView:
        """Changes the trip note from the screen. The model takes no part, so it is quick and free.
        It reads the new note with the next message."""
        if conversation_id in self._running:
            raise Busy
        config = _config(conversation_id)
        saved = await self._agent.aget_state(config)
        if saved.next:
            raise NoteNotChanged(RETRY_FIRST)
        state = saved.values
        before = brief_of(state)
        if not state:
            async with self._sessions() as session:
                before = (await load_profile(session, user_key)).note()
        try:
            after = edit.apply(before)
            after.check()
            for name in _places(after) - _places(before):
                await self._engine.check_place(name)
        except ProviderError as error:
            raise NoteNotChanged(str(error)) from error
        except ValueError as error:
            raise NoteNotChanged(WRONG_NOTE) from error
        # After "model" there is nothing left to do, so the conversation waits for a message.
        update = out_of_date(state, before, after) | {"brief": after.model_dump(mode="json")}
        await self._agent.aupdate_state(config, update, as_node="model")
        await self._drop_old_steps(conversation_id)
        return await self.view(conversation_id)

    async def retry(self, conversation_id: uuid.UUID, user_key: str) -> AsyncIterator[Event]:
        """Goes on from the step that failed. Everything before it is saved and not repeated."""

        async def prepare(context: AgentContext, config: dict[str, Any]) -> None:
            if not (await self._agent.aget_state(config)).next:
                raise NothingToRetry

        async for event in self._answer(conversation_id, user_key, prepare):
            yield event

    async def _answer(
        self, conversation_id: uuid.UUID, user_key: str, prepare: Prepare
    ) -> AsyncIterator[Event]:
        if conversation_id in self._running:
            yield Event(type="error", text=BUSY)
            return
        events: asyncio.Queue[Event | None] = asyncio.Queue()
        # A separate task: closing the page must not cut a search in half and leave the
        # saved conversation with a question that has no answer.
        task = asyncio.create_task(self._run(conversation_id, user_key, prepare, events))
        self._running[conversation_id] = task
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
        prepare: Prepare,
        events: asyncio.Queue[Event | None],
    ) -> None:
        context = AgentContext(
            self._engine, self._fixtures, self._sessions, conversation_id, user_key
        )
        config = _config(conversation_id)
        letters = Letters()
        try:
            async for mode, data in self._agent.astream(
                await prepare(context, config),
                config,
                context=context,
                stream_mode=["values", "messages", "custom"],
            ):
                if mode == "values":
                    view = await self._to_view(conversation_id, data)
                    events.put_nowait(Event(type="view", view=view))
                elif mode == "custom":
                    events.put_nowait(Event(type="status", text=data["status"]))
                elif isinstance(data[0], AIMessageChunk):
                    if data[0].text and (text := letters.add(data[0].id, data[0].text)):
                        events.put_nowait(Event(type="delta", text=text))
                    # Only the first piece of a call has its name.
                    for call in data[0].tool_call_chunks:
                        if stage := STAGES.get(call["name"] or ""):
                            events.put_nowait(Event(type="stage", text=stage))
            await self._drop_old_steps(conversation_id)
        except NothingToRetry:
            events.put_nowait(Event(type="error", text=NOTHING_TO_RETRY))
        except Exception as error:
            log.exception("Conversation %s failed", conversation_id)
            events.put_nowait(Event(type="error", text=explain(error), can_retry=True))
        finally:
            # Before the end is announced, so the next message can come at once.
            self._running.pop(conversation_id, None)
            events.put_nowait(None)

    async def _drop_old_steps(self, conversation_id: uuid.UUID) -> None:
        """LangGraph saves the whole conversation again after every step, about 2 MB for a long one.
        Going on with a finished answer needs only the last save.
        """
        try:
            await self._agent.checkpointer.aprune([str(conversation_id)])
        except NotImplementedError:
            pass  # The memory used in tests has nothing to clean.
        except Exception:
            log.warning("Old steps of %s stay in the database", conversation_id, exc_info=True)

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
        answers: list[str] = []
        for message in messages:
            answers = []
            if isinstance(message, HumanMessage):
                entries.append(Entry(role="user", text=message.content[-1]["text"]))
            elif isinstance(message, AIMessage) and message.text.strip():
                text, answers = split_answers(message.text)
                if text:
                    entries.append(Entry(role="assistant", text=text))
            elif proposal := proposals.get(_proposal_id(message)):
                entries.append(Entry(role="proposal", proposal=proposal))
            elif ideas := _artifact(message).get("ideas"):
                entries.append(Entry(role="ideas", ideas=ideas))
            elif routes := _artifact(message).get("routes"):
                entries.append(Entry(role="routes", routes=routes))
            elif savings := _artifact(message).get("savings"):
                entries.append(Entry(role="savings", savings=savings))
            elif tours := _artifact(message).get("tours"):
                entries.append(Entry(role="tours", tours=tours))
            elif plan := _artifact(message).get("plan"):
                # The model sometimes corrects its plan at once. Only the last version counts.
                if entries and entries[-1].role == "plan":
                    entries.pop()
                entries.append(Entry(role="plan", plan=plan))
        brief = brief_of(state)
        async with self._sessions() as session:
            trip = await session.get(Trip, conversation_id)
            # A choice made for another city or other dates no longer counts.
            if trip:
                proposal = await session.get_one(Proposal, trip.proposal_id)
                if is_outdated(proposal, brief, trip.kind):
                    trip = None
            cost = await cost_of_trip(session, trip) if trip else Decimal()
        cards = outings_of(state)
        outings = Outings(cards=cards, total_price=cost_of(cards))
        return ChatView(
            id=conversation_id,
            brief=brief,
            missing=brief.missing(),
            entries=entries,
            chosen=ChosenVariant(
                proposal_id=trip.proposal_id,
                kind=trip.kind,
                has_plan=trip.plan is not None,
                total_price=cost + outings.total_price,
                over_budget=_over(brief, cost + outings.total_price),
            )
            if trip
            else None,
            outings=outings,
            answers=answers,
            search_needed=bool(entries) and not brief.missing() and not state.get("found"),
        )

    async def _proposals(self, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID | None, ProposalView]:
        if not (wanted := list(ids)):
            return {}
        async with self._sessions() as session:
            rows = list(await session.scalars(select(Proposal).where(Proposal.id.in_(wanted))))
            wanted = offer_ids(variant for row in rows for variant in row.variants)
            offers = await load_offers(session, wanted)
        return {row.id: _proposal_view(row, offers) for row in rows}


def _places(brief: TripBrief) -> set[str | None]:
    return {brief.destination, *brief.origins, *(stop.city for stop in brief.route)}


def _config(conversation_id: uuid.UUID) -> dict[str, Any]:
    return {"configurable": {"thread_id": str(conversation_id)}}


def _next_step(brief: TripBrief, what: str = "destination") -> str:
    if missing := brief.missing():
        return f"The {what} is in the note now. Ask about: {', '.join(missing)}."
    return f"The {what} is in the note now and nothing is missing. Call search_offers."


def _user_message(
    text: str,
    brief: TripBrief,
    pressed: str | None = None,
    outings: Iterable[TourCard] = (),
    known: str = "",
) -> HumanMessage:
    note = brief.model_dump_json(exclude_defaults=True, exclude={"tour": {"offer_id"}})
    context = f"Today is {date.today():%A, %Y-%m-%d}. Trip note: {note}"
    if added := ", ".join(f"{card.number} {card.name}" for card in outings):
        context += f"\nDay tours in the trip: {added}"
    if known:
        context += f"\n{known}"
    if pressed:
        context += f"\nThe user pressed the button on a card. {pressed}"
    context = f"<context>{context}</context>"
    return HumanMessage([{"type": "text", "text": context}, {"type": "text", "text": text}])


def _artifact(message: AnyMessage) -> dict[str, Any]:
    """What a tool prepared for the screen."""
    return (message.artifact if isinstance(message, ToolMessage) else None) or {}


def _proposal_id(message: AnyMessage) -> uuid.UUID | None:
    saved = _artifact(message).get("proposal_id")
    return uuid.UUID(saved) if saved else None


def _proposal_view(row: Proposal, offers: dict[uuid.UUID, AnyOffer]) -> ProposalView:
    variants = []
    brief = TripBrief.model_validate(row.brief)
    checked = []
    pairs = {saved["kind"]: Pair.of(saved, offers) for saved in row.variants}
    cheapest = pairs["cheapest"]
    for saved in row.variants:
        pair = pairs[saved["kind"]]
        flight = pair.flight
        parts = flight, *pair.stays, *pair.rides, pair.tour, pair.road, pair.hire
        checked += [offer.checked_at for offer in parts if offer]
        variants.append(
            Variant(
                kind=saved["kind"],
                why=saved["why"],
                flight=flight,
                stay=pair.stay,
                after=pair.after,
                tour=_long_tour(pair, brief),
                more=list(pair.more),
                rides=list(pair.rides),
                road=pair.road,
                hire=pair.hire,
                total_price=pair.total,
                currency=pair.stay.currency,
                over_budget=_over(brief, pair.total),
                extra_price=pair.total - cheapest.total
                if pair is not cheapest and same_unpriced(pair, cheapest)
                else None,
                gains=gains(pair, cheapest) if pair is not cheapest else [],
                cautions=[
                    *(["suma bez ceny wynajmu auta"] if brief.rents_car and not pair.hire else []),
                    *cautions(pair, (brief.adults or 1) + len(brief.children_ages)),
                ],
                airline_links=airline_links(flight, brief.adults or 1, brief.children_ages)
                if flight
                else [],
                other_prices=other_prices(flight, brief.adults or 1, len(brief.children_ages))
                if flight
                else [],
            )
        )
    return ProposalView(
        id=row.id,
        destination=brief.destination,
        route=brief.route,
        variants=variants,
        airbnb_url=row.airbnb_url,
        warnings=row.warnings,
        # Some prices are remembered for a few hours, so show the oldest check.
        checked_at=min(checked),
    )


def _long_tour(pair: Pair, brief: TripBrief) -> TourCard | None:
    if not (pair.tour and brief.tour):
        return None
    words = brief.tour.model_dump(include={"name", "extra"})
    return TourCard.of(pair.tour, brief.tour.number, start=pair.stay.check_out, **words)


def _over(brief: TripBrief, cost: Decimal) -> Decimal | None:
    budget = brief.total_budget()
    return cost - budget if budget and cost > budget else None
