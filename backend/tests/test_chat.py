"""Whole conversations through the API with a scripted model. Needs `docker compose up -d db`."""

import asyncio
import json
import uuid
from datetime import date, timedelta
from decimal import Decimal

import httpx
import pytest
from langchain_core.exceptions import ModelAPIError, ModelRateLimitError
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import delete, select

from app import db
from app.agent import failures, guard
from app.agent.chat import ChatService
from app.agent.graph import build_agent
from app.agent.memory import open_memory
from app.agent.stand_in import StandInModel
from app.api.chat import get_chat, get_user_key
from app.config import Settings
from app.main import app
from app.models import ModelCall, Proposal
from app.search.providers.openfootball import Match
from app.search.schemas import TourOffer
from tests.test_agent_parts import FLIGHTS, STAYS, FakeEngine, stay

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


class Stream(Script):
    """Sends a line in pieces, as the real models do."""

    def _stream(self, messages, *args, **kwargs):
        line = self._generate(messages).generations[0].message
        # Real models send the usage as a piece too, and the answer is refused without it.
        used = AIMessageChunk("", usage_metadata=line.usage_metadata)
        yield ChatGenerationChunk(message=used)
        for letter in line.text:
            yield ChatGenerationChunk(message=AIMessageChunk(letter))
        for number, made in enumerate(line.tool_calls):
            name = {"name": made["name"], "args": "", "id": made["id"], "index": number}
            rest = {"name": None, "args": json.dumps(made["args"]), "id": None, "index": number}
            for piece in (name, rest):
                yield ChatGenerationChunk(message=AIMessageChunk("", tool_call_chunks=[piece]))


def call(name: str, **arguments) -> AIMessage:
    return AIMessage("", tool_calls=[{"name": name, "args": arguments, "id": uuid.uuid4().hex}])


class FakeFixtures:
    async def search(self, league, team, start, end):
        return [Match(day=date(2027, 5, 9), hour=None, home="FC Barcelona", away="Osasuna")]


class Talk:
    def __init__(self, client: httpx.AsyncClient, service: ChatService, engine) -> None:
        self.client, self.service, self.engine = client, service, engine
        self.id = ""

    async def say(self, text: str, **more) -> list[dict]:
        if not self.id:
            self.id = (await self.client.post("/api/conversations")).json()["id"]
        return await self.post("messages", {"text": text, **more})

    async def post(self, action: str, body: dict | None = None) -> list[dict]:
        url = f"/api/conversations/{self.id}/{action}"
        response = await self.client.post(url, json=body)
        assert response.status_code == 200, response.text
        assert "no-transform" in response.headers["cache-control"]
        lines = response.text.splitlines()
        return [json.loads(line[6:]) for line in lines if line.startswith("data: ")]

    async def state(self) -> dict:
        config = {"configurable": {"thread_id": self.id}}
        return (await self.service._agent.aget_state(config)).values

    async def entries(self) -> list[dict]:
        return (await self.client.get(f"/api/conversations/{self.id}")).json()["entries"]


@pytest.fixture
async def talk(database):
    user = f"test-{uuid.uuid4()}"
    async with db.SessionFactory() as session:
        await session.execute(delete(ModelCall))
        await session.commit()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:

        def start(model: BaseChatModel, name: str = HAIKU, memory=None, **limits) -> Talk:
            settings = Settings(_env_file=None, **limits)
            agent = build_agent(model, name, settings, memory or InMemorySaver())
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
    assert [v["extra_price"] and Decimal(v["extra_price"]) for v in variants] == [None, 700, 2200]
    assert variants[0]["gains"] == [] and "ocena gości 8,2 zamiast 6" in variants[1]["gains"]
    assert await chat.entries() == events[-1]["view"]["entries"]
    facts = next(m.text for m in reversed((await chat.state())["messages"]) if m.type == "tool")
    assert (
        "sensible: 600 PLN | WAW 2027-05-08 09:00" in facts and "Hotel 1500 | rating 8.2" in facts
    )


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


def cards_of(view: dict) -> list[list[tuple[str, str]]]:
    shown = [e["proposal"] for e in view["entries"] if e["role"] == "proposal"]
    return [[(v["kind"], v["stay"]["name"]) for v in p["variants"]] for p in shown]


async def test_others_come_from_saved_offers_and_then_from_further_away(talk):
    pick = {"flight": "F2", "stay": "S2", "why": "x"}
    model = Script(
        lines=[
            call("update_trip_brief", changes=NOTE | {"budget": 3000}),
            call("search_offers"),
            call("show_more", what="stays"),
            call("propose_trip", cheapest_why="x", sensible=pick, comfortable=None),
            AIMessage("Wybierz"),
            call("show_more", what="stays"),
            call("propose_trip", cheapest_why="x", sensible=None, comfortable=None),
            AIMessage("Droższy, ale lepszy"),
            call("show_more", what="stays"),
            call("propose_trip", cheapest_why="x", sensible=pick, comfortable=None),
            AIMessage("Wracam do pierwszych"),
        ]
    )
    chat = talk(model, monthly_limit_per_user_usd=100, monthly_limit_usd=100)
    await chat.say("hej")
    chat.engine.outskirts = [stay(3500, 9.2, stars=4)]
    view = (await chat.say("jakieś inne?"))[-1]["view"]
    answers = [m.text for m in model.seen[-1] if isinstance(m, ToolMessage)]
    assert "Nothing is on the cards yet" in answers[2]
    # The stay for 3000 was saved, but over the budget, so the code looked further as well.
    assert "Hotel 3000" in answers[4] and "S4 | 3500" in answers[4]
    assert "Next to the dearest card so far, 2100 PLN" in answers[4]
    assert "cheapest: 1300 PLN more, and it is better in: ocena gości 9 zamiast 8,2" in answers[4]
    assert "All new ones are over the budget" in answers[4]
    assert cards_of(view)[1] == [("cheapest", "Hotel 3000")]
    last = [e["proposal"] for e in view["entries"] if e["role"] == "proposal"][-1]
    assert "Najtańsza podróż z wcześniejszych kart kosztuje 1400 zł" in last["warnings"][-1]
    searches = len(chat.engine.stay_queries)
    view = (await chat.say("a jeszcze inne?"))[-1]["view"]
    assert len(chat.engine.stay_queries) == searches  # Looking further once is enough.
    # Going back to a stay from the first cards compares all offers again.
    assert cards_of(view)[2] == cards_of(view)[0]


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


WALK = {"what": "Spacer", "hour": "17:00", "place": "Barceloneta", "again": True}


async def test_screen_knows_which_cards_are_being_made(talk):
    lines = [call("update_trip_brief", changes=NOTE), call("search_offers"), AIMessage("Już")]
    events = await talk(Stream(lines=lines), monthly_limit_usd=100).say("hej")
    assert [e["text"] for e in events if e["type"] == "stage"] == ["proposal"]
    assert "".join(e["text"] for e in events if e["type"] == "delta") == "Już"


async def test_choice_and_plan_are_saved_and_checked(talk):
    week = [day(n, WALK) for n in range(8, 15)]
    unnamed = {"what": "Mecz Barcelony", "hour": "18:00", "place": "Camp Nou"}
    match = unnamed | {"match": "M1"}
    too_late = [*week, day(15, {"what": "Kolacja", "hour": "21:00", "place": "Port"})]
    airport = {"what": "Bądź na lotnisku", "hour": "07:00", "place": "Aeropuerto de Barcelona"}
    good = [week[0], day(9, match) | {"sight": "Camp Nou"}, *week[2:], day(15, airport)]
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
            call("choose_variant", kind="comfortable", words="wybieram wariant"),
            call("choose_variant", kind="sensible", words="Rozsądny"),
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
    assert "Osasuna plays away" in answers[3]
    assert "needs match: one of M1" in answers[6]
    assert answers[4].startswith("Saved")  # The day of the flight home was missing, code adds it.
    assert "they are free from 2027-05-08 10:45 to 2027-05-15 07:00" in answers[5]
    assert answers[7].startswith("Saved")
    proposal = next(e["proposal"] for e in view["entries"] if e["role"] == "proposal")
    assert view["chosen"] == {
        "proposal_id": proposal["id"],
        "kind": "sensible",
        "has_plan": True,
        "total_price": "2100",
        "over_budget": None,
    }
    [plan] = [e["plan"] for e in view["entries"] if e["role"] == "plan"]
    assert [i["hour"] for i in plan["days"][0]["items"]] == ["10:00", "17:00"]
    assert [i["what"] for i in plan["days"][-1]["items"]] == ["Odlot do domu, lotnisko BCN"]
    assert [d["sight"] for d in plan["days"][:2]] == [None, "Camp Nou"]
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


GOOD = {"flight": "F2", "stay": "S2", "why": "ok"}
CARDS = [
    call("update_trip_brief", changes=NOTE),
    call("search_offers"),
    call("propose_trip", cheapest_why="x", sensible=GOOD, comfortable=None),
    AIMessage("Wybierz"),
]


@pytest.fixture
def no_waiting(monkeypatch):
    monkeypatch.setattr(guard, "WAITS", (0, 0))


async def test_overloaded_model_is_asked_again(talk, no_waiting):
    model = Script(lines=[ModelAPIError("503"), ModelRateLimitError("429"), AIMessage("jestem")])
    events = await talk(model).say("hej")
    assert [e["text"] for e in events if e["type"] == "status"] == [guard.ASKING_AGAIN] * 2
    assert events[-1]["view"]["entries"][-1]["text"] == "jestem"


async def test_database_keeps_only_the_last_step(talk, no_waiting):
    lines = [
        call("update_trip_brief", changes=NOTE),
        AIMessage("Szukać?"),
        ValueError("broken"),
        AIMessage("Dobrze."),
    ]
    async with open_memory(db.engine.url.render_as_string(hide_password=False)) as memory:
        chat = talk(Script(lines=lines), memory=memory)
        await chat.say("Barcelona")
        config = {"configurable": {"thread_id": chat.id}}
        assert len([step async for step in memory.alist(config)]) == 1
        # A broken answer keeps its steps, and goes on from the last one.
        [*_, failed] = await chat.say("Tak")
        assert failed["can_retry"]
        await chat.post("retry")
        assert [e["text"] for e in await chat.entries()] == [
            *("Barcelona", "Szukać?"),
            *("Tak", "Dobrze."),
        ]
        assert len([step async for step in memory.alist(config)]) == 1


async def test_retry_goes_on_without_a_new_search(talk, no_waiting):
    model = Script(lines=[*CARDS[:2], *[ModelAPIError("503")] * 3, *CARDS[2:]])
    chat = talk(model)
    failed = (await chat.say("hej"))[-1]
    assert (failed["type"], failed["text"]) == ("error", failures.OVERLOADED)
    assert failed["can_retry"]
    saved = (await chat.client.get(f"/api/conversations/{chat.id}")).json()
    assert saved["can_retry"]
    searches = len(chat.engine.flight_queries)
    view = (await chat.post("retry"))[-1]["view"]
    assert [e["role"] for e in view["entries"]] == ["user", "proposal", "assistant"]
    assert len(chat.engine.flight_queries) == searches
    assert (await chat.post("retry"))[-1]["type"] == "error"


async def test_empty_account_is_not_asked_again(talk):
    error = ModelRateLimitError("429")
    error.code = "insufficient_quota"
    model = Script(lines=[error, AIMessage("x")])
    assert (await talk(model).say("hej"))[-1]["text"] == failures.NO_FUNDS
    assert len(model.lines) == 1


async def test_button_saves_the_choice_and_a_new_city_hides_it(talk):
    rome = call("update_trip_brief", changes={"destination": "Rzym"})
    model = Script(lines=[*CARDS, AIMessage("Zapisane"), rome, AIMessage("Szukam")])
    chat = talk(model)
    await chat.say("hej")
    view = (await chat.say("Wybieram ten", choice="sensible"))[-1]["view"]
    assert view["chosen"]["kind"] == "sensible"
    assert "Saved: sensible" in model.seen[-1][-1].text
    assert (await chat.state())["chosen"] is True

    async def chosen_on_the_list() -> bool:
        return (await chat.client.get("/api/conversations")).json()[0]["chosen"]

    assert await chosen_on_the_list() is True
    assert (await chat.say("jednak Rzym"))[-1]["view"]["chosen"] is None
    assert await chosen_on_the_list() is False
    assert (await chat.state())["chosen"] is False


async def test_choice_on_flexible_dates_survives_new_questions(talk):
    """The cards may show other days than the note, and the choice moves the note to them."""
    exact = {"departure_date", "return_date"}
    note = {k: v for k, v in NOTE.items() if k not in exact}
    note |= {"when": {"first_day": "2027-05-03", "last_day": "2027-05-24"}, "nights": 7}
    dates = {"departure_date": "2027-05-08", "return_date": "2027-05-15"}
    model = Script(
        lines=[
            call("update_trip_brief", changes=note),
            *CARDS[1:],
            AIMessage("Zapisane"),
            call("update_trip_brief", changes=dates | {"style": "mecz"}),
            AIMessage("ok"),
            call("update_trip_brief", changes={"departure_date": "2027-05-09"}),
            AIMessage("Szukam"),
        ]
    )
    chat = talk(model, monthly_limit_per_user_usd=100, monthly_limit_usd=100)
    await chat.say("hej")
    view = (await chat.say("Wybieram ten", choice="sensible"))[-1]["view"]
    assert {k: view["brief"][k] for k in dates} == dates
    assert view["brief"]["flex_days"] == 0
    # The list shows the days of the choice, not the ones from before it.
    [listed] = (await chat.client.get("/api/conversations")).json()
    assert listed["departure_date"] == view["brief"]["departure_date"]
    assert (await chat.say("a jest mecz?"))[-1]["view"]["chosen"]["kind"] == "sensible"
    assert (await chat.say("jednak dzień później"))[-1]["view"]["chosen"] is None


async def test_summer_break_has_no_matches(talk):
    july = {"start": "2027-07-02", "end": "2027-07-09"}
    model = Script(
        lines=[call("find_matches", league="de.1", team="Bayern", **july), AIMessage("ok")]
    )
    await talk(model).say("jest mecz?")
    assert "summer break" in model.seen[-1][-1].text


async def test_model_cannot_choose_for_the_user(talk):
    choose = call("choose_variant", kind="sensible", words="biorę rozsądny")
    model = Script(lines=[*CARDS, choose, AIMessage("ok")])
    chat = talk(model)
    await chat.say("hej")
    view = (await chat.say("a jest tam ładnie?"))[-1]["view"]
    assert view["chosen"] is None
    assert "did not write that" in model.seen[-1][-1].text


async def test_weaker_comfortable_variant_is_refused(talk):
    weak = {"flight": "F3", "stay": "S2", "why": "x"}

    def propose(**more):
        return call("propose_trip", cheapest_why="x", sensible=None, comfortable=weak, **more)

    model = Script(lines=[*CARDS[:2], propose(), propose(exclude=["S3"]), AIMessage("ok")])
    view = (await talk(model).say("hej"))[-1]["view"]
    refused, shown = [m.text for m in model.seen[-1] if isinstance(m, ToolMessage)][2:]
    assert "F2 + S3 for 3600 PLN is better" in refused
    assert "4 stars" in refused
    assert "cards are on the screen" in shown
    assert view["entries"][1]["role"] == "proposal"


async def test_island_is_not_saved_as_a_city(talk):
    crete = call("update_trip_brief", changes=NOTE | {"destination": "Kreta"})
    model = Script(lines=[crete, AIMessage("Chania czy Iraklion?")])
    view = (await talk(model).say("na Kretę"))[-1]["view"]
    assert "duża wyspa" in model.seen[-1][-1].text
    assert view["brief"]["destination"] is None
    # Only the place is wrong, so nobody has to ask about the rest again.
    assert view["brief"]["origins"] == NOTE["origins"]
    assert view["missing"] == ["destination"]


def excursion(days=1) -> TourOffer:
    return TourOffer(
        provider="viator",
        seller="Viator",
        total_price=Decimal(600),
        currency="PLN",
        url=f"https://example.com/tour/{days}",
        code="X1",
        name="Montserrat Day Trip from Barcelona",
        people=2,
        price_per_person=Decimal(300),
        days=days,
        minutes=600,
        excluded=["Lunch", "Basilica entrance"],
    )


PICK = {"number": "T1", "name": "Montserrat", "why": "Góry", "extra": "Bilet do bazyliki"}
TOURS = [
    call("search_tours", wish="Montserrat day trip"),
    call("show_tours", picks=[PICK]),
    AIMessage("Którą wybierasz?"),
]


async def test_day_tour_joins_the_trip_the_plan_and_the_pdf(talk):
    outing = {"what": "Wycieczka", "hour": "08:00", "place": "Montserrat", "tour": "T1"}
    week = [day(n, WALK) for n in range(8, 15)]
    good = [week[0], day(9, outing), *week[2:], day(15)]
    lines = [*CARDS, AIMessage("Zapisane"), *TOURS, AIMessage("Dodane")]
    lines += [call("save_day_plan", days=[*week, day(15)]), call("save_day_plan", days=good)]
    lines += [call("save_day_plan", days=good)]  # corrects itself, but only one plan is shown
    model = Script(lines=[*lines, AIMessage("Gotowe"), AIMessage("Usunięte")])
    chat = talk(model, max_steps=20, monthly_limit_per_user_usd=100, monthly_limit_usd=100)
    chat.engine.trips = [excursion()]
    await chat.say("hej")
    await chat.say("Wybieram", choice="sensible")
    [shown] = [e for e in (await chat.say("a wycieczka?"))[-1]["view"]["entries"] if e["tours"]]
    assert shown["tours"]["cards"][0]["extra"] == "Bilet do bazyliki"
    view = (await chat.say("Dodaj", tour="T1"))[-1]["view"]
    assert view["chosen"]["total_price"] == "2700"
    assert [c["name"] for c in view["outings"]["cards"]] == ["Montserrat"]
    assert "cost 2700" not in model.seen[-1][-1].text  # this note has no budget
    view = (await chat.say("ułóż plan"))[-1]["view"]
    assert "T1, Montserrat, has to be in the plan" in model.seen[-3][-1].text
    [plan] = [e["plan"] for e in view["entries"] if e["plan"]]
    assert plan["days"][1]["items"][0]["what"] == "Montserrat"
    pdf = await chat.client.get(f"/api/conversations/{chat.id}/pdf")
    assert pdf.status_code == 200
    view = (await chat.say("Usuń", drop_tour="T1"))[-1]["view"]
    assert view["outings"]["cards"] == []
    assert view["chosen"]["total_price"] == "2100"


async def test_tour_is_not_added_without_the_words_of_the_user(talk):
    model = Script(
        lines=[
            call("update_trip_brief", changes=NOTE),
            *TOURS,
            call("add_tour", tour="T1", words="biorę Montserrat"),
            AIMessage("ok"),
        ]
    )
    chat = talk(model)
    chat.engine.trips = [excursion()]
    await chat.say("hej")
    view = (await chat.say("ładnie tam?"))[-1]["view"]
    assert view["outings"]["cards"] == []


async def test_long_tour_gives_two_stays_and_a_new_date_removes_it(talk):
    def nights(price: int, start: int, end: int):
        return stay(price, 9.0, 4, date(2027, 5, start), date(2027, 5, end))

    pair = {"flight": "F2", "stay": "S1", "second_stay": "S2", "why": "ok"}
    wrong = pair | {"second_stay": "S1"}
    model = Script(
        lines=[
            call("update_trip_brief", changes=NOTE),
            call("search_tours", wish="Pyrenees trek", min_days=2, max_days=3),
            *TOURS[1:],
            call("search_offers"),
            call("propose_trip", cheapest_why="x", sensible=wrong, comfortable=None),
            call("propose_trip", cheapest_why="x", sensible=pair, comfortable=None),
            AIMessage("Wybierz"),
            call("update_trip_brief", changes={"return_date": "2027-05-16"}),
            AIMessage("Szukam"),
        ]
    )
    chat = talk(model, max_steps=20, monthly_limit_per_user_usd=100, monthly_limit_usd=100)
    chat.engine.trips = [excursion(3)]
    chat.engine.hotels = [nights(100, 8, 9), nights(400, 11, 15)]
    await chat.say("hej")
    view = (await chat.say("Dodaj", tour="T1"))[-1]["view"]
    refused = [m.text for m in model.seen[-2] if isinstance(m, ToolMessage)][-1]
    assert "these dates do not fit together" in refused
    [cards] = [e["proposal"]["variants"] for e in view["entries"] if e["proposal"]]
    assert [Decimal(v["total_price"]) for v in cards] == [1500, 1700]
    assert cards[0]["after"]["check_in"] == "2027-05-11"
    assert (cards[0]["tour"]["name"], cards[0]["tour"]["start"]) == ("Montserrat", "2027-05-09")
    view = (await chat.say("wracamy dzień później"))[-1]["view"]
    assert view["brief"]["tour"] is None
    assert "The tours are gone" in model.seen[-1][-1].text


async def test_change_of_people_asks_about_the_budget(talk):
    lonely = NOTE | {"budget": 6000}
    lines = [call("update_trip_brief", changes=lonely)]
    lines += [call("update_trip_brief", changes={"adults": 4})]
    lines += [call("update_trip_brief", changes={"adults": 3, "budget": 9000})]
    lines += [call("update_trip_brief", changes={"destination": "Kreta"}), AIMessage("Już")]
    model = Script(lines=lines)
    await talk(model, monthly_limit_per_user_usd=100, monthly_limit_usd=100).say("hej")
    answers = [m.text for m in model.seen[-1] if isinstance(m, ToolMessage)]
    assert "was given for 2. Ask what it is for 4" in answers[1]
    assert "was given for" not in answers[0] + answers[2]
    assert "choose the best base there yourself" in answers[3]


async def test_old_prices_are_told_with_the_choice(talk):
    model = Script(lines=[*CARDS, AIMessage("Zapisane"), AIMessage("Zapisane")])
    chat = talk(model, monthly_limit_per_user_usd=100, monthly_limit_usd=100)
    await chat.say("hej")
    await chat.say("Wybieram", choice="sensible")
    assert "prices were checked" not in model.seen[-1][-1].text
    async with db.SessionFactory() as session:
        proposal = await session.scalar(
            select(Proposal).where(Proposal.conversation_id == uuid.UUID(chat.id))
        )
        proposal.created_at -= timedelta(hours=6)
        await session.commit()
    await chat.say("Wybieram", choice="sensible")
    assert "The prices were checked 6 hours ago" in model.seen[-1][-1].text
