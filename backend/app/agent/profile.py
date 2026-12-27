"""What is usual for a person, so that a new conversation does not start from nothing."""

from collections.abc import Iterable
from typing import Annotated, Any, Self

from langchain.tools import tool
from langgraph.types import Command
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.context import Runtime, answer
from app.agent.plan_tools import was_said
from app.agent.state import Age, Car, Rejected, TripBrief
from app.models import Conversation, Profile, Proposal
from app.search.places import plain
from app.search.schemas import PlaceName

# How many of the last cards tell what somebody turned down, before they have a profile.
RECENT = 20
MAX_REJECTED = 100
# Only the newest go to the model: every line costs in each later question.
TOLD = 30


class Usual(BaseModel):
    """The same fields as in the trip note, which starts from them."""

    origins: Annotated[list[PlaceName], Field(max_length=3)] = []
    adults: int | None = Field(None, ge=1, le=8)
    children_ages: Annotated[list[Age], Field(max_length=7)] = []
    cabin_bags: int = Field(0, ge=0, le=8)
    checked_bags: int = Field(0, ge=0, le=16)
    # What they drive, for the trips by car.
    car: Car | None = None


class UsualChanges(BaseModel):
    """What the model may change. A field left out keeps its value."""

    origins: Annotated[list[PlaceName], Field(min_length=1, max_length=3)] | None = Field(
        None, description="Cities they usually fly from, home first, basic form of the name"
    )
    adults: int | None = Field(None, ge=1, le=8)
    children_ages: Annotated[list[Age], Field(max_length=7)] | None = None
    cabin_bags: int | None = Field(None, ge=0, le=8, description="For the whole group")
    checked_bags: int | None = Field(None, ge=0, le=16, description="For the whole group")
    car: Car | None = Field(None, description="What their car burns. Always the whole of it")


class ProfileData(BaseModel):
    # None until the person says or corrects something: then it follows their last trip.
    usual: Usual | None = None
    rejected: Annotated[list[Rejected], Field(max_length=MAX_REJECTED)] = []

    @model_validator(mode="after")
    def name_each_place_once(self) -> Self:
        self.rejected = list({plain(r.place): r for r in self.rejected}.values())
        return self


class Known(BaseModel):
    """What the app knows about a person and shows them."""

    usual: Usual
    # Read from the last trip, not confirmed by the person.
    guessed: bool
    rejected: list[Rejected]

    def note(self) -> TripBrief:
        return TripBrief.model_validate(self.usual.model_dump())

    def for_model(self) -> str:
        """Goes with the first message only. The model reads it again with the whole talk."""
        lines = []
        if usual := self.usual.model_dump_json(exclude_defaults=True).strip("{}"):
            lines.append(f"The note starts from what is usual for this person: {usual}.")
        if self.rejected:
            places = "; ".join(map(_reason, self.rejected[-TOLD:]))
            lines.append(f"Places they turned down on earlier trips: {places}.")
        return "\n".join(lines)

    def turned_down(self, name: str) -> Rejected | None:
        """`name` is like "Rzym, Włochy", and turning down Italy turns down Rome too."""
        parts = {plain(name), *(plain(part) for part in name.split(","))}
        return next((r for r in self.rejected if plain(r.place) in parts), None)


async def load_profile(session: AsyncSession, user_key: str) -> Known:
    row = await session.get(Profile, user_key)
    data = ProfileData.model_validate(row.data) if row else None
    if data and data.usual:
        return Known(usual=data.usual, guessed=False, rejected=data.rejected)
    briefs = [
        TripBrief.model_validate(brief)
        for brief in await session.scalars(
            select(Proposal.brief)
            .join(Conversation, Conversation.id == Proposal.conversation_id)
            .where(Conversation.user_key == user_key)
            .order_by(Proposal.created_at.desc())
            .limit(RECENT)
        )
    ]
    # A trip by car says nothing about the airport.
    last = next((b for b in briefs if b.origins), briefs[0] if briefs else TripBrief())
    usual = Usual.model_validate(last.model_dump(include=set(Usual.model_fields)))
    if data is None:
        data = ProfileData(rejected=[r for b in reversed(briefs) for r in b.rejected])
    return Known(usual=usual, guessed=True, rejected=data.rejected)


async def save_profile(session: AsyncSession, user_key: str, data: ProfileData) -> None:
    await session.merge(Profile(user_key=user_key, data=data.model_dump(mode="json")))
    await session.commit()


async def note_rejected(
    session: AsyncSession, user_key: str, before: TripBrief, after: TripBrief
) -> None:
    """Remembers places turned down in this conversation, and forgets one they want after all."""
    then, now = ({plain(r.place): r for r in b.rejected} for b in (before, after))
    if then.keys() == now.keys():
        return
    known = await load_profile(session, user_key)
    places = {plain(r.place): r for r in known.rejected}
    places |= {key: r for key, r in now.items() if key not in then}
    for key in then.keys() - now.keys():
        places.pop(key, None)
    await _change(session, user_key, known, rejected=places.values())


@tool
async def remember(
    words: str,
    runtime: Runtime,
    usual: UsualChanges | None = None,
    forget_places: list[str] | None = None,
) -> Command:
    """Save what is usual for this person for their next trips. Only when they say that something \
is always so, such as "zawsze latam z Gdańska", or ask to remember or forget it. This trip alone \
belongs in update_trip_brief.

    Args:
        words: The exact words of their latest message that say so.
        usual: Only the fields they named. The others stay.
        forget_places: Places turned down before that they no longer mind.
    """
    if not was_said(words, runtime.state["messages"]):
        return answer(runtime, "Not saved. The user did not write that.")
    context = runtime.context
    async with context.sessions() as session:
        known = await load_profile(session, context.user_key)
        gone = {plain(place) for place in forget_places or []}
        changed = usual.model_dump(exclude_none=True) if usual else {}
        await _change(
            session,
            context.user_key,
            known,
            usual=known.usual.model_copy(update=changed) if changed else None,
            rejected=[r for r in known.rejected if plain(r.place) not in gone],
        )
    text = "Saved for the next trips. If it changes this trip too, call update_trip_brief."
    return answer(runtime, text)


async def _change(
    session: AsyncSession,
    user_key: str,
    known: Known,
    rejected: Iterable[Rejected],
    usual: Usual | None = None,
) -> None:
    kept = None if known.guessed else known.usual
    places: list[Any] = list(rejected)[-MAX_REJECTED:]
    await save_profile(session, user_key, ProfileData(usual=usual or kept, rejected=places))


def _reason(rejected: Rejected) -> str:
    return f"{rejected.place} ({rejected.why})" if rejected.why else rejected.place
