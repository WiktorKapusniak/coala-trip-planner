"""A free replacement for the language model, used when there is no API key.

It understands one kind of message, such as
"Warszawa - Barcelona, 2027-05-08 do 2027-05-15, 2 osoby, 5000 zł",
and calls the same tools in the same order as a real model. The searches and prices are real.
"""

import re
import uuid
from datetime import date
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

HELP = (
    "Działam teraz bez prawdziwego AI, więc rozumiem tylko proste zdania, na przykład: "
    "„Warszawa - Barcelona, 2027-05-08 do 2027-05-15, 2 osoby, 5000 zł”."
)
ROUTE = re.compile(r"([^\W\d][\w .]*?)\s*(?:->|→|–|-)\s*([^\W\d][\w ]*)")
ISO_DATE = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
POLISH_DATE = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b")
PEOPLE = re.compile(r"(\d)\s*(?:os|doros)", re.IGNORECASE)
BUDGET = re.compile(r"(\d[\d ]*)\s*(?:zł|pln)", re.IGNORECASE)
CHOICE = re.compile(r"wybieram.*?(najta|rozs|wygod)", re.IGNORECASE)
KINDS = {"najta": "cheapest", "rozs": "sensible", "wygod": "comfortable"}
PAIR = re.compile(r"^(\w+): (?:(F\d+) \+ )?(S\d+) =", re.MULTILINE)


class StandInModel(BaseChatModel):
    @property
    def _llm_type(self) -> str:
        return "stand-in"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "StandInModel":
        return self

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        answer = _answer(messages)
        read = sum(len(m.text) for m in messages) // 4
        written = len(answer.text) // 4
        answer.usage_metadata = {
            "input_tokens": read,
            "output_tokens": written,
            "total_tokens": read + written,
        }
        return ChatResult(generations=[ChatGeneration(message=answer)])


def _answer(messages: list[BaseMessage]) -> AIMessage:
    last = messages[-1]
    if isinstance(last, HumanMessage):
        text = last.content[-1]["text"] if last.content else ""
        if "Call search_offers" in last.text:
            return _call("search_offers")
        if "pressed the button" in last.text:
            return AIMessage("Zapisałem Twój wybór.")
        if choice := CHOICE.search(text):
            return _call("choose_variant", kind=KINDS[choice[1].lower()], words=choice[0])
        changes = read_trip(text)
        return _call("update_trip_brief", changes=changes) if changes else AIMessage(HELP)
    if not isinstance(last, ToolMessage):
        return AIMessage(HELP)
    if last.name == "update_trip_brief":
        if "Missing" in last.text or "Not saved" in last.text:
            return AIMessage(f"Czegoś mi jeszcze brakuje. {HELP}")
        return _call("search_offers")
    if last.name == "choose_variant" and last.text.startswith("Saved"):
        return AIMessage("Zapisałem Twój wybór.")
    if last.name == "search_offers":
        pairs = {kind: (flight, stay) for kind, flight, stay in PAIR.findall(last.text)}
        if not pairs:
            return AIMessage("Nic nie znalazłem. Spróbuj innych dat albo innego miasta.")
        return _call(
            "propose_trip",
            cheapest_why="Najniższa cena ze wszystkich sprawdzonych połączeń i noclegów.",
            sensible=_choice(pairs.get("sensible"), "Dobre oceny i wygodne godziny lotu."),
            comfortable=_choice(pairs.get("comfortable"), "Wyższy standard i mniej przesiadek."),
        )
    if "Call find_savings" in last.text:
        return _call("find_savings")
    if last.name == "find_savings":
        return AIMessage("Ta podróż przekracza budżet. Sprawdziłem, co obniży jej cenę.")
    if "on the screen" in last.text:
        return AIMessage("Gotowe. Porównaj trzy warianty i napisz, co zmienić.")
    return AIMessage("Coś poszło nie tak przy przygotowaniu propozycji. Spróbuj jeszcze raz.")


def _choice(pair: tuple[str, str] | None, why: str) -> dict[str, Any] | None:
    return {"flight": pair[0] or None, "stay": pair[1], "why": why} if pair else None


def _call(name: str, **arguments: Any) -> AIMessage:
    call = {"name": name, "args": arguments, "id": f"call_{uuid.uuid4().hex}"}
    return AIMessage("", tool_calls=[call])


def read_trip(text: str) -> dict[str, Any]:
    found: dict[str, Any] = {}
    dates = [(int(y), int(m), int(d)) for y, m, d in ISO_DATE.findall(text)]
    dates += [(int(y), int(m), int(d)) for d, m, y in POLISH_DATE.findall(text)]
    try:
        days = sorted(date(*parts).isoformat() for parts in dates)
    except ValueError:
        days = []
    if days:
        found["departure_date"] = days[0]
    if len(days) > 1:
        found["return_date"] = days[-1]
    if route := ROUTE.search(POLISH_DATE.sub(" ", ISO_DATE.sub(" ", text))):
        found |= {"origins": [route[1].strip()], "destination": route[2].strip()}
    if people := PEOPLE.search(text):
        found["adults"] = int(people[1])
    if budget := BUDGET.search(text):
        found["budget"] = int(budget[1].replace(" ", ""))
    return found
