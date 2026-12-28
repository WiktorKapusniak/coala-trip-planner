"""Turns a loose time, such as "the second half of September", into days.

The model says which time the user named. Counting days is left to this code, because the model
used to move a trip out of the time it was asked for.
"""

from calendar import monthrange
from datetime import date, timedelta
from itertools import groupby, pairwise
from typing import Literal

from pydantic import BaseModel, Field

SATURDAY = 5
DAY = timedelta(days=1)

Part = Literal[
    "whole", "beginning", "middle", "end", "first half", "second half",
    "week 1", "week 2", "week 3", "week 4", "last week", "turn",
    "any weekend", "weekend 1", "weekend 2", "weekend 3", "last weekend", "long weekend",
]  # fmt: skip

# The first and the last day of a month. A week has one day more, so that seven nights fit in it.
DAYS: dict[str, tuple[int, int]] = {
    "whole": (1, 31),
    "beginning": (1, 10),
    "middle": (10, 20),
    "end": (21, 31),
    "first half": (1, 15),
    "second half": (16, 31),
    "week 1": (1, 8),
    "week 2": (8, 15),
    "week 3": (15, 22),
    "week 4": (22, 29),
}


class When(BaseModel):
    """A loose time in the user's own terms. The code works out the days and the year."""

    month: int | None = Field(None, ge=1, le=12)
    part: Part = Field(
        "whole",
        description="Of the month. turn: the end of this month and the beginning of the next. "
        "long weekend: one with a public holiday in Poland, without a month the next one",
    )
    to_month: int | None = Field(
        None,
        ge=1,
        le=12,
        description="Only for a time that ends in another month or part. June or July: 6 to 7",
    )
    to_part: Part = Field(
        "whole", description="With to_month. Third or fourth week of July: 7 week 3 to 7 week 4"
    )
    year: int | None = Field(None, description="Only if the user said it")
    first_day: date | None = Field(
        None,
        description="With last_day and without a month, only when the user gave days: from 10 to "
        "25 May, or 10 to 17 May but it may move by two days, which is 8 to 19 May",
    )
    last_day: date | None = None


class Period(BaseModel):
    """The trip has to start and end within these days."""

    first: date
    last: date
    # Only trips that take in a whole Saturday and Sunday.
    weekend: bool = False

    def holds(self, start: date, end: date) -> bool:
        return self.first <= start and end <= self.last

    def fit(self, nights: int) -> tuple[date, date, int]:
        """The dates in the middle, and by how many days the trip may move to stay inside.

        A trip longer than the period starts on its first day, and somebody has to agree to that.
        """
        count = (self.last - self.first).days - nights + 1
        starts = [self.first + timedelta(days=i) for i in range(count)]
        if self.weekend:
            starts = [s for s in starts if s.weekday() in weekend_starts(nights)] or starts
        if not starts:
            return self.first, self.first + timedelta(days=nights), 0
        start = starts[(len(starts) - 1) // 2]
        return (
            start,
            start + timedelta(days=nights),
            max((starts[-1] - start).days, (start - starts[0]).days),
        )


def weekend_starts(nights: int) -> list[int]:
    """Days of the week, Monday is 0, from which a trip takes in Saturday and Sunday."""
    return [day for day in range(SATURDAY) if day + nights > SATURDAY]


def resolve(when: When) -> tuple[Period, int | None]:
    """The days, and the usual number of nights if the name of the time says it.

    Without a year it is the next such time that is still ahead or not over yet.
    """
    if when.first_day or when.last_day:
        if not (when.first_day and when.last_day) or when.first_day >= when.last_day:
            raise ValueError("first_day has to be before last_day, and both are needed")
        return _ahead(Period(first=when.first_day, last=when.last_day)), None
    if when.part == "long weekend" and (found := long_weekends(when)):
        first, last = found[0]
        nights = max(3, (last - first).days)
        # Three free days are short, so many people leave after work on the evening before.
        return _ahead(Period(first=last - timedelta(days=nights), last=last)), nights
    if when.month is None:
        raise ValueError("when needs a month, or first_day and last_day")
    nights = 3 if when.part == "long weekend" else 2 if "weekend" in when.part else None
    this_year = date.today().year
    years = [when.year] if when.year else [this_year - 1, this_year, this_year + 1]
    for year in years:
        period = _in_year(when, year)
        left = (period.last - max(period.first, date.today())).days
        if left >= min(nights or 2, (period.last - period.first).days):
            break
    return _ahead(period), nights


def _ahead(period: Period) -> Period:
    if period.last <= date.today():
        raise ValueError(f"{period.last} is in the past. Leave out a year the user did not say")
    return period.model_copy(update={"first": max(period.first, date.today())})


def _in_year(when: When, year: int) -> Period:
    first, last = _span(year, when.month, when.part)
    # The turn of July and August already ends in August, but the model tends to add 8 as well.
    if when.to_month and when.part != "turn":
        later = year + (when.to_month < when.month)
        last = _span(later, when.to_month, when.to_part)[1]
    if last <= first:
        raise ValueError("this time ends before it starts")
    return Period(first=first, last=last, weekend="weekend" in when.part)


def _span(year: int, month: int, part: Part) -> tuple[date, date]:
    size = monthrange(year, month)[1]
    end = date(year, month, size)
    if part == "last week":
        return end - timedelta(days=7), end
    if part == "turn":
        return end - timedelta(days=6), end + timedelta(days=7)
    if part in ("any weekend", "long weekend"):
        return date(year, month, 1), end
    if "weekend" in part:
        days = [date(year, month, d) for d in range(1, size + 1)]
        saturdays = [d for d in days if d.weekday() == SATURDAY]
        saturday = saturdays[-1 if part == "last weekend" else int(part[-1]) - 1]
        return saturday - 2 * DAY, saturday + 2 * DAY
    first, last = DAYS[part]
    return date(year, month, first), date(year, month, min(last, size))


def long_weekends(when: When | None = None) -> list[tuple[date, date]]:
    """Runs of at least three free days around a Polish holiday that are still ahead: those in
    the months of `when`, or all within about a year."""
    year = date.today().year
    years = [when.year] if when and when.year else [year, year + 1]
    free = {day: holidays_of(y).get(day) for y in {*years, year, year + 1} for day in _free_days(y)}
    runs = []
    for _, run in groupby(enumerate(sorted(free)), lambda pair: pair[1] - pair[0] * DAY):
        days = [day for _, day in run]
        holidays = [day for day in days if free[day]]
        if len(days) < 3 or not holidays or days[0] <= date.today():
            continue
        if when and when.month:
            months = {when.month, when.to_month or when.month}
            if not any(d.month in months and d.year in years for d in holidays):
                continue
        runs.append((days[0], days[-1]))
    if when and when.month:  # Without a year only the nearest such month counts.
        return [r for r in runs if (r[0] - runs[0][0]).days < 180]
    return runs


def _free_days(year: int) -> set[date]:
    """Weekends and holidays, with a single working day between them taken off."""
    first = date(year, 1, 1)
    days = [first + timedelta(days=i) for i in range((date(year + 1, 1, 1) - first).days)]
    free = [d for d in days if d.weekday() >= SATURDAY or d in holidays_of(year)]
    return {*free, *(a + DAY for a, b in pairwise(free) if b - a == 2 * DAY)}


def holidays_of(year: int) -> dict[date, bool]:
    easter = easter_of(year)
    corpus_christi = easter + timedelta(days=60)
    fixed = "01-01 01-06 05-01 05-03 08-15 11-01 11-11 12-24 12-25 12-26"
    days = [date.fromisoformat(f"{year}-{day}") for day in fixed.split()]
    return dict.fromkeys([easter, easter + DAY, corpus_christi, *days], True)


def easter_of(year: int) -> date:
    """The anonymous Gregorian algorithm."""
    a, b, c = year % 19, year // 100, year % 100
    d = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    e = (32 + 2 * (b % 4) + 2 * (c // 4) - d - c % 4) % 7
    f = d + e - 7 * ((a + 11 * d + 22 * e) // 451) + 114
    return date(year, f // 31, f % 31 + 1)
