"""Whole conversations through the API with a scripted model. Needs `docker compose up -d db`."""

import asyncio
import json
import uuid
from datetime import date
from decimal import Decimal

import httpx
import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import delete, select

from app import db
from app.agent import guard
from app.agent.chat import ChatService
from app.agent.graph import build_agent
from app.agent.stand_in import StandInModel
from app.api.chat import get_chat, get_user_key
from app.config import Settings
from app.main import app
from app.models import ModelCall
from app.search.providers.openfootball import Match
from tests.test_agent_parts import FLIGHTS, STAYS, FakeEngine

HAIKU = "anthropic:claude-haiku-5-5"
SENTENCE = "Warszawa - Barcelona, 2027-05-08 do 2027-05-15, 2 osoby, 2000 zł"
NOTE = {
    "origins": ["Warszawa"],
    "destination": "Barcelona",
    "departure_date": "2027-05-08",
    "return_date": "2027-05-15",
    "adults": 2,
}


class Script(BaseChatModel):
    """Says prepared lines one by one and remembers what it was shown."""

    lines: list
    seen: list = []

    @property
    def _llm_type(self) -> str:
        return "script"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, *args, **kwargs):
        self.seen.append(messages)
        line = self.lines.pop(0)
        if isinstance(line, Exception):
            raise line
        usage = {"input_tokens": 1_000_000, "output_tokens": 0, "total_tokens": 1000}
        message = line.model_copy(update={"usage_metadata": usage})
        return ChatResult(generations=[ChatGeneration(message=message)])


def call(name: str, **arguments) -> AIMessage:
    return AIMessage("", tool_calls=[{"name": name, "args": arguments, "id": uuid.uuid4().hex}])


class FakeFixtures:
    async def search(self, league, team, start, end):
        return [Match(day=date(2027, 5, 9), hour=None, home="FC Barcelona", away="Osasuna")]


class Talk:
    def __init__(self, client: httpx.AsyncClient, service: ChatService, engine) -> None:
        self.client, self.service, self.engine = client, service, engine
        self.id = ""

    async def say(self, text: str) -> list[dict]:
        if not self.id:
            self.id = (await self.client.post("/api/conversations")).json()["id"]
        url = f"/api/conversations/{self.id}/messages"
        response = await self.client.post(url, json={"text": text})
        assert response.status_code == 200, response.text
        lines = response.text.splitlines()
        return [json.loads(line[6:]) for line in lines if line.startswith("data: ")]

    async def entries(self) -> list[dict]:
        return (await self.client.get(f"/api/conversations/{self.id}")).json()["entries"]


@pytest.fixture
async def talk(database):
    user = f"test-{uuid.uuid4()}"
    async with db.SessionFactory() as session:
        await session.execute(delete(ModelCall))
        await session.commit()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:

        def start(model: BaseChatModel, name: str = HAIKU, **limits) -> Talk:
            settings = Settings(_env_file=None, **limits)
            agent = build_agent(model, name, settings, InMemorySaver())
            engine = FakeEngine(FLIGHTS, STAYS)
            service = ChatService(agent, engine, FakeFixtures(), db.SessionFactory)
            app.dependency_overrides[get_chat] = lambda: service
            app.dependency_overrides[get_user_key] = lambda: user
            return Talk(client, service, engine)

        yield start
    app.dependency_overrides.clear()
    await db.engine.dispose()


async def test_stand_in_goes_from_a_sentence_to_three_cards(talk):
    chat = talk(StandInModel(), "stand-in")
    events = await chat.say(SENTENCE)
    assert [e["text"] for e in events if e["type"] == "status"]
    assert not [e for e in events if e["type"] == "error"]
    user, proposal, closing = events[-1]["view"]["entries"]
    assert (user["role"], user["text"]) == ("user", SENTENCE)
    assert closing["role"] == "assistant"
    variants = proposal["proposal"]["variants"]
    assert [v["kind"] for v in variants] == ["cheapest", "sensible", "comfortable"]
    assert [Decimal(v["total_price"]) for v in variants] == [1400, 2100, 3600]
    assert [v["over_budget"] and Decimal(v["over_budget"]) for v in variants] == [None, 100, 1600]
    assert await chat.entries() == events[-1]["view"]["entries"]


async def test_model_cannot_replace_the_cheapest_or_invent_offers(talk):
    good = {"flight": "F2", "stay": "S2", "why": "ok"}
    made_up = {"flight": "F99", "stay": "S1", "why": "best price ever"}
    model = Script(
        lines=[
            call("update_trip_brief", changes=NOTE),
            call("search_offers"),
            call("propose_trip", cheapest_why="x", sensible=made_up, comfortable=None),
            call("propose_trip", cheapest_why="x", sensible=good, comfortable=None),
            AIMessage("Gotowe"),
        ]
    )
    events = await talk(model).say("hej")
    answers = [m.text for m in model.seen[-1] if isinstance(m, ToolMessage)]
    assert "there is no flight F99" in answers[2]
    shown = [e for e in events[-1]["view"]["entries"] if e["role"] == "proposal"]
    assert len(shown) == 1
    assert Decimal(shown[0]["proposal"]["variants"][0]["total_price"]) == 1400


async def test_changing_the_note_makes_old_offers_useless(talk):
    pick = {"flight": "F1", "stay": "S1", "why": "x"}
    model = Script(
        lines=[
            call("update_trip_brief", changes=NOTE),
            call("search_offers"),
            call("update_trip_brief", changes={"adults": 4}),
            call("propose_trip", cheapest_why="x", sensible=pick, comfortable=None),
            AIMessage("Szukam jeszcze raz"),
        ]
    )
    events = await talk(model).say("hej")
    assert "No current offers" in model.seen[-1][-1].text
    assert [e["role"] for e in events[-1]["view"]["entries"]] == ["user", "assistant"]


async def test_two_tools_at_once_run_only_the_first(talk):
    calls = [
        {"name": "update_trip_brief", "args": {"changes": NOTE}, "id": "first"},
        {"name": "search_offers", "args": {}, "id": "second"},
    ]
    both = AIMessage("", tool_calls=calls)
    model = Script(lines=[both, AIMessage("ok")])
    await talk(model).say("hej")
    first, second = [m.text for m in model.seen[-1] if isinstance(m, ToolMessage)]
    assert "Saved" in first and "Skipped" in second


async def test_agent_stops_after_too_many_steps(talk):
    model = Script(lines=[call("search_offers") for _ in range(10)])
    events = await talk(model, max_steps=3).say("hej")
    assert events[-1]["view"]["entries"][-1]["text"] == guard.TOO_MANY_STEPS
    assert len(model.lines) == 7


async def test_spending_limit_stops_the_next_question(talk):
    # Every scripted answer reads a million tokens: 0.10 USD, or 0.50 as a long question.
    model = Script(lines=[AIMessage("raz"), AIMessage("dwa")])
    chat = talk(model, monthly_limit_per_user_usd=0.4)
    await chat.say("hej")
    events = await chat.say("hej")
    assert events[-1]["view"]["entries"][-1]["text"] == guard.NO_MONEY_FOR_USER
    assert len(model.lines) == 1
    async with db.SessionFactory() as session:
        calls = list(await session.scalars(select(ModelCall)))
    assert [c.cost_usd for c in calls] == [Decimal("0.5")]


async def test_talk_goes_on_after_the_model_fails(talk):
    model = Script(lines=[RuntimeError("no connection"), AIMessage("już działam")])
    chat = talk(model)
    events = await chat.say("hej")
    assert events[-1]["type"] == "error"
    assert "no connection" not in events[-1]["text"]
    events = await chat.say("halo")
    assert events[-1]["view"]["entries"][-1]["text"] == "już działam"


async def test_interrupted_tool_call_is_closed(talk):
    model = Script(lines=[AIMessage("dalej")])
    chat = talk(model)
    chat.id = (await chat.client.post("/api/conversations")).json()["id"]
    config = {"configurable": {"thread_id": chat.id}}
    await chat.service._agent.aupdate_state(
        config, {"messages": [call("search_offers")]}, as_node="model"
    )
    await chat.say("jesteś?")
    assert [type(m).__name__ for m in model.seen[0][-3:]] == [
        "AIMessage",
        "ToolMessage",
        "HumanMessage",
    ]


async def test_empty_answer_becomes_a_sentence(talk):
    events = await talk(Script(lines=[AIMessage("")])).say("hej")
    assert events[-1]["view"]["entries"][-1]["text"] == guard.NO_ANSWER


async def test_other_peoples_conversations_are_hidden(talk):
    chat = talk(StandInModel(), "stand-in")
    await chat.say("hej")
    app.dependency_overrides[get_user_key] = lambda: "somebody else"
    assert (await chat.client.get(f"/api/conversations/{chat.id}")).status_code == 404


def day(number: int, *items: dict) -> dict:
    return {"day": f"2027-05-{number:02}", "title": "Dzień", "items": list(items)}


WALK = {"what": "Spacer", "hour": "17:00", "place": "Barceloneta"}


async def test_choice_and_plan_are_saved_and_checked(talk):
    week = [day(n, WALK) for n in range(8, 15)]
    unnamed = {"what": "Mecz Barcelony", "hour": "18:00", "place": "Camp Nou"}
    match = unnamed | {"match": "M1"}
    too_late = [*week, day(15, {"what": "Kolacja", "hour": "21:00", "place": "Port"})]
    good = [week[0], day(9, match), *week[2:], day(15)]
    no_number = [week[0], day(9, unnamed), *good[2:]]
    model = Script(
        lines=[
            call("update_trip_brief", changes=NOTE),
            call("search_offers"),
            call(
                "propose_trip",
                cheapest_why="x",
                sensible={"flight": "F2", "stay": "S2", "why": "ok"},
                comfortable=None,
            ),
            AIMessage("Wybierz"),
            call("save_day_plan", days=good),
            call("choose_variant", kind="comfortable"),
            call("choose_variant", kind="sensible"),
            call("find_matches", league="es.1", team="Barcelona"),
            call("save_day_plan", days=week),
            call("save_day_plan", days=too_late),
            call("save_day_plan", days=no_number),
            call("save_day_plan", days=good),
            AIMessage("Gotowe"),
        ]
    )
    chat = talk(model, max_steps=20, monthly_limit_per_user_usd=100, monthly_limit_usd=100)
    await chat.say("hej")
    view = (await chat.say("Wybieram wariant rozsądny"))[-1]["view"]
    answers = [m.text for m in model.seen[-1] if isinstance(m, ToolMessage)][3:]
    assert "choose a variant first" in answers[0]
    assert "no comfortable variant" in answers[1]
    assert "They land 2027-05-08 10:00 and fly home 2027-05-15 09:00" in answers[2]
    assert "M1 | 2027-05-09 | hour not confirmed" in answers[3]
    assert "Write exactly these days" in answers[4]
    assert "they are free from 2027-05-08 10:45 to 2027-05-15 07:00" in answers[5]
    assert "needs match: one of M1" in answers[6]
    assert answers[7].startswith("Saved")
    proposal = next(e["proposal"] for e in view["entries"] if e["role"] == "proposal")
    assert view["chosen"] == {"proposal_id": proposal["id"], "kind": "sensible"}
    [plan] = [e["plan"] for e in view["entries"] if e["role"] == "plan"]
    assert [i["hour"] for i in plan["days"][0]["items"]] == ["10:00", "17:00"]
    assert [i["what"] for i in plan["days"][-1]["items"]] == ["Odlot do domu, lotnisko BCN"]
    [event] = plan["days"][1]["items"]
    assert event["hour"] is None
    assert event["what"] == "FC Barcelona – Osasuna"
    assert "niepotwierdzona" in event["note"]
    assert event["map_url"].endswith("query=Camp+Nou%2C+Barcelona")


async def test_changing_only_the_budget_keeps_the_offers(talk):
    model = Script(
        lines=[
            call("update_trip_brief", changes=NOTE),
            call("search_offers"),
            call("update_trip_brief", changes={"budget": 9000}),
            AIMessage("ok"),
        ]
    )
    await talk(model).say("hej")
    assert "still valid" in model.seen[-1][-1].text


async def test_stand_in_saves_the_choice(talk):
    chat = talk(StandInModel(), "stand-in")
    await chat.say(SENTENCE)
    view = (await chat.say("Wybieram wariant najtańszy"))[-1]["view"]
    assert view["chosen"]["kind"] == "cheapest"


async def test_restart_waits_for_the_answer(talk):
    chat = talk(StandInModel(), "stand-in")
    chat.id = (await chat.client.post("/api/conversations")).json()["id"]
    answer = asyncio.create_task(chat.say(SENTENCE))
    await chat.engine.asked.wait()
    await chat.service.close()
    assert (await answer)[-1]["view"]["entries"][-1]["role"] == "assistant"
