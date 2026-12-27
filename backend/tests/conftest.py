# ruff: noqa: E402
import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any

SERVER = os.environ.get("TEST_DATABASE_SERVER", "postgresql://coala:coala@localhost:5433")
# Set before the app reads its settings: tests get their own database and never a paid model.
os.environ["DATABASE_URL"] = f"{SERVER.replace('://', '+psycopg://')}/coala_test"
for name in ("AI_MODEL", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GOOGLE_API_KEY"):
    os.environ[name] = "stand-in" if name == "AI_MODEL" else ""

import psycopg
import pytest

from app.config import settings
from app.search import schemas
from app.search.places import Place
from app.search.providers import skiplagged

# Whatever .env says, tests run without accounts. The ones about login build their own.
settings.supabase_url = settings.supabase_publishable_key = None
settings.local_without_login = True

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


class _AnyDate(type):
    def __instancecheck__(cls, value: object) -> bool:
        return isinstance(value, date)


class FixedDate(date, metaclass=_AnyDate):
    @classmethod
    def today(cls) -> date:
        return cls(2026, 12, 23)


# Some test files make a query while they are loaded, before any fixture runs.
schemas.date = FixedDate


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch: pytest.MonkeyPatch) -> None:
    """The recorded answers are for May 2027, so the tests must not depend on the clock."""
    for name, module in list(sys.modules.items()):
        if name.startswith(("app.", "evals.")) and getattr(module, "date", None) is date:
            monkeypatch.setattr(module, "date", FixedDate)


@pytest.fixture(autouse=True)
def no_gap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(skiplagged, "GAP", 0)


@pytest.fixture(scope="session")
def database() -> None:
    try:
        with psycopg.connect(f"{SERVER}/postgres", autocommit=True, connect_timeout=3) as server:
            found = server.execute("select 1 from pg_database where datname = 'coala_test'")
            if not found.fetchone():
                server.execute("create database coala_test")
    except psycopg.OperationalError:
        # GitHub always starts a database. Skipping there would show green without these tests.
        if os.environ.get("CI"):
            raise
        pytest.skip("database is not running")
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)
