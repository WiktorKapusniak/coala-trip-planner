"""The daily check of the sources: a failure must never look like a good answer."""

import pytest

from app.search.providers.base import ProviderError
from scripts.check_sources import check, report


def answers(*values):
    """One value for each question. An exception is raised."""
    left = list(values)

    async def ask():
        value = left.pop(0)
        if isinstance(value, Exception):
            raise value
        return value

    return ask


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        (ProviderError("Kiwi: 403"), "ProviderError: Kiwi: 403"),
        (KeyError("price"), "cannot read the answer, KeyError: 'price'"),
        ([], "answered with nothing"),
        (None, "answered with nothing"),
    ],
)
async def test_broken_source_is_named(answer, problem):
    questions = {"good": answers(["offer"]), "bad": answers(answer, answer)}
    assert await check(questions, pause=0) == {"bad": problem}


async def test_busy_source_gets_a_second_chance_and_good_ones_are_asked_once():
    questions = {"good": answers(1), "busy": answers(ProviderError("wait"), ["offer"])}
    assert await check(questions, pause=0) == {}


def test_text_from_a_source_does_not_break_the_table():
    table = report(["a", "b"], {"b": "x | y\n| z"})
    assert table.splitlines()[2:] == ["| a | works |", "| b | BROKEN: x / y / z |"]
