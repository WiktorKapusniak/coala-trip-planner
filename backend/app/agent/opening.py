"""Checks a plan of the days against opening hours. The model does not know that a museum rests on
Mondays, and once it planned two such museums for one Monday."""

import asyncio
from collections.abc import Awaitable, Callable, Iterable
from datetime import date, datetime, time, timedelta
from typing import Any

from opening_hours import OpeningHours, ParserError

from app.search.providers.sights import Sight

# One question a second, so more would hold the plan back for too long.
MAX_SIGHTS = 12
PATIENCE = 15
CLOSED = "Closed then"
SOURCE = "według OpenStreetMap"

Visit = tuple[date, str, str]  # day, hour, place
Find = Callable[[str, str], Awaitable[Sight]]


async def sights_of(places: Iterable[tuple[str, str]], find: Find) -> dict[tuple[str, str], Sight]:
    """What is known in time about each place, by its name and town."""
    wanted = list(dict.fromkeys(places))[:MAX_SIGHTS]
    tasks = {place: asyncio.create_task(find(*place)) for place in wanted}
    if tasks:
        _, late = await asyncio.wait(tasks.values(), timeout=PATIENCE)
        for task in late:
            task.cancel()
        await asyncio.gather(*late, return_exceptions=True)
    return {place: task.result() for place, task in tasks.items() if not task.cancelled()}


def open_hours(sight: Sight, day: date) -> list[tuple[time, time]] | None:
    """The hours of one day, none when it is closed. None when it cannot be read."""
    if not sight.hours:
        return None
    try:
        hours = OpeningHours(sight.hours, country=sight.country)
    except (ParserError, ValueError):
        return None
    midnight = datetime.combine(day, time())
    found = []
    for start, end, state, *_ in hours.intervals(midnight, midnight + timedelta(days=1)):
        if str(state) == "unknown":
            return None
        if str(state) == "open":
            found.append((start.time(), end.time() if end.date() == day else time.max))
    return found


def is_open(hours: list[tuple[time, time]], at: time) -> bool:
    return any(start <= at < end for start, end in hours)


def said(hours: list[tuple[time, time]]) -> str:
    if not hours:
        return "zamknięte cały dzień"
    if hours == [(time(), time.max)]:
        return "otwarte całą dobę"
    ends = (f"{a:%H:%M}–{'24:00' if b == time.max else f'{b:%H:%M}'}" for a, b in hours)
    return f"otwarte {', '.join(ends)}"


def add_notes(plan: dict[str, Any], notes: dict[Visit, str]) -> None:
    """Puts what is known about the hours under the items of a ready plan."""
    for day in plan["days"]:
        for item in day["items"]:
            visit = (date.fromisoformat(day["day"]), item["hour"], item["place"])
            if visit in notes and not item["note"]:
                item["note"] = notes[visit]
