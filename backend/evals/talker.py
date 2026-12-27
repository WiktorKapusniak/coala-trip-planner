"""Holds the test talks with a model, checks them and writes them down."""

import asyncio
import json
import time
import uuid
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import delete, func, select

from app import db
from app.agent.chat import ChatService
from app.agent.graph import build_agent
from app.config import Settings
from app.models import Conversation, ModelCall
from app.search.engine import SearchEngine
from evals.talks import ALWAYS, Check, Say, Talk, Turn
from evals.world import Fixtures

AT_ONCE = 4

# What was said, what happened and how many seconds it took.
type Done = list[tuple[Say, Turn, float]]


class Tester:
    """One person who says what is written in the talk."""

    def __init__(self, service: ChatService) -> None:
        self._service = service
        self.user = f"eval-{uuid.uuid4()}"

    async def talk(self, talk: Talk) -> Done:
        async with db.SessionFactory() as session:
            conversation = Conversation(user_key=self.user)
            session.add(conversation)
            await session.commit()
            here = conversation.id
        done = []
        for say in talk.says:
            clock = time.monotonic()
            turn = await self._say(here, say)
            done.append((say, turn, time.monotonic() - clock))
            if turn.errors:
                break  # The next message would only repeat the error.
        return done

    async def _say(self, here: uuid.UUID, say: Say) -> Turn:
        events = [e async for e in self._service.send(here, self.user, say.text, **say.button)]
        config = {"configurable": {"thread_id": str(here)}}
        messages = (await self._service._agent.aget_state(config)).values.get("messages", [])
        last = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=0)
        answers = [m for m in messages[last:] if isinstance(m, AIMessage)]
        return Turn(
            tools=[call["name"] for m in answers for call in m.tool_calls],
            text="\n".join(m.text for m in answers if m.text.strip()),
            view=(await self._service.view(here)).model_dump(mode="json"),
            facts="\n".join(m.text for m in messages if isinstance(m, HumanMessage | ToolMessage)),
            errors=[e.text for e in events if e.type == "error"],
        )


def problems(say: Say, turn: Turn) -> list[str]:
    return [found for check in (*ALWAYS, *say.checks) if (found := _tried(check, turn))]


def _tried(check: Check, turn: Turn) -> str | None:
    """A fault in a check must not lose talks that are already paid for."""
    try:
        return check(turn)
    except Exception as error:
        return f"the check itself broke: {error!r}"


def write_down(talk: Talk, done: Done) -> str:
    lines = [f"# {talk.name}"]
    for say, turn, seconds in done:
        lines += [f"\n> {say.text}\n", f"_{seconds:.0f} s, tools: {', '.join(turn.tools)}_\n"]
        lines += [turn.text, *(f"\n**WRONG:** {p}" for p in problems(say, turn))]
    return "\n".join(lines) + "\n"


async def run_all(
    model: BaseChatModel,
    name: str,
    engine: SearchEngine,
    talks: list[Talk],
    max_usd: float,
    out: Path,
) -> int:
    """How many checks failed."""
    async with db.SessionFactory() as session:
        # The guard counts the calls of this month, and every run has its own limit.
        await session.execute(delete(ModelCall))
        await session.commit()
    config = Settings(monthly_limit_usd=max_usd, monthly_limit_per_user_usd=max_usd)
    agent = build_agent(model, name, config, InMemorySaver())
    service = ChatService(agent, engine, Fixtures(), db.SessionFactory)
    turns = asyncio.Semaphore(AT_ONCE)

    async def one(talk: Talk) -> Done:
        async with turns:
            return await Tester(service).talk(talk)

    results = await asyncio.gather(*(one(talk) for talk in talks), return_exceptions=True)
    failed = report(talks, results, out)
    async with db.SessionFactory() as session:
        calls, cost = (
            await session.execute(
                select(func.count(), func.coalesce(func.sum(ModelCall.cost_usd), 0))
            )
        ).one()
    print(f"{name}: {calls} calls, {cost:.4f} USD, {failed} problems. The talks are in {out}")
    return failed


def report(talks: list[Talk], results: list[Done | BaseException], out: Path) -> int:
    """Prints what is wrong, saves the talks and returns the number of problems."""
    failed = 0
    out.mkdir(parents=True, exist_ok=True)
    for talk, done in zip(talks, results, strict=True):
        if isinstance(done, BaseException):
            failed += 1
            print(f"FAILED {talk.name}: broke off with {done!r}")
            continue
        wrong = [p for say, turn, _ in done for p in problems(say, turn)]
        failed += len(wrong)
        print(f"{'FAILED' if wrong else 'ok':7}{talk.name} ({sum(s for *_, s in done):.0f} s)")
        for problem in wrong:
            print(f"         {problem}")
        (out / f"{talk.name}.md").write_text(write_down(talk, done))
        views: list[Any] = [turn.view for _, turn, _ in done]
        (out / f"{talk.name}.json").write_text(json.dumps(views, ensure_ascii=False, indent=1))
    return failed
