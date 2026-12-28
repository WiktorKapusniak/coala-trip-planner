"""The Polish school year, for families with children at school.

The dates follow the rules of the ministry (the regulation on the organisation of the school year of
11 August 2017), so nobody has to write them down every year. Only the two weeks of the winter break
are chosen for each region, and nobody knows here in which one they live.
"""

from collections.abc import Iterable
from datetime import date, timedelta

from app.agent.period import SATURDAY, easter_of, holidays_of

DAY = timedelta(days=1)
FRIDAY = 4
AT_SCHOOL = range(6, 19)


def lessons_lost(first: date, last: date, ages: Iterable[int]) -> int:
    """How many days of lessons a trip takes, or 0 when no child goes to school."""
    if not any(age in AT_SCHOOL for age in ages):
        return 0
    return sum(_has_lessons(first + n * DAY) for n in range((last - first).days + 1))


def may_be_winter_break(first: date, last: date) -> bool:
    """The breaks of all the regions fall between the middle of January and the end of February."""
    return first >= date(first.year, 1, 15) and last <= date(first.year, 3, 1)


def _has_lessons(day: date) -> bool:
    if day.weekday() >= SATURDAY or day in holidays_of(day.year):
        return False
    easter = easter_of(day.year)
    return not (
        _last_day(day.year) < day < _first_day(day.year)
        or (day.month == 12 and day.day >= 23)
        or easter - 3 * DAY <= day <= easter + 2 * DAY
    )


def _last_day(year: int) -> date:
    """The first Friday after 20 June."""
    day = date(year, 6, 21)
    return day + (FRIDAY - day.weekday()) % 7 * DAY


def _first_day(year: int) -> date:
    """1 September, or the Monday after it when it is a Friday or at the weekend."""
    day = date(year, 9, 1)
    return day if day.weekday() < FRIDAY else day + (7 - day.weekday()) * DAY
