import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.search import schemas
from app.search.places import Place

FIXTURES = Path(__file__).parent / "fixtures"
WARSAW = Place("Warsaw", "Poland", 52.23, 21.01)
BARCELONA = Place("Barcelona", "Spain", 41.39, 2.16)


def load(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / name).read_text())


class FakeTool:
    """Stands in for an MCP server: returns prepared answers and remembers the questions."""

    def __init__(self, *answers: dict[str, Any] | Exception) -> None:
        self.answers = list(answers)
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(arguments)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class FakePlaces:
    async def resolve(self, text: str) -> Place:
        return {"Warszawa": WARSAW, "Barcelona": BARCELONA}[text]


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch: pytest.MonkeyPatch) -> None:
    """The recorded answers are for May 2027, so the tests must not depend on the clock."""

    class FixedDate(date):
        @classmethod
        def today(cls) -> date:
            return cls(2026, 12, 23)

    monkeypatch.setattr(schemas, "date", FixedDate)
