"""Loose times: the days they mean and the promise that a trip stays inside them."""

from datetime import date, datetime

import pytest

from app.agent import period
from app.agent.period import When, long_weekends, resolve
from app.agent.state import BriefChanges, TripBrief
from app.search import schemas
from app.search.providers.kiwi import KiwiFlights, build_arguments
from tests.conftest import BARCELONA, WARSAW, FakeTool, load

EDGES = ("departureDate", "returnDateTo")
NOTE = TripBrief(origins=["Kraków"], destination="Split", adults=2)


@pytest.fixture(autouse=True)
def christmas(monkeypatch):
    class Today(date):
        @classmethod
        def today(cls) -> date:
            return date(2026, 12, 23)

    monkeypatch.setattr(period, "date", Today)
    monkeypatch.setattr(schemas, "date", Today)


def planned(nights: int | None = 7, **when) -> TripBrief:
    return NOTE.updated(BriefChanges(when=When(**when), nights=nights))


def days(note: TripBrief) -> list[str]:
    return [f"{d:%d.%m.%y}" for d in (note.period.first, note.period.last)]


@pytest.mark.parametrize(
    ("when", "first", "last"),
    [
        ({"month": 9, "part": "second half"}, "16.09.27", "30.09.27"),
        ({"month": 5, "part": "beginning"}, "01.05.27", "10.05.27"),
        ({"month": 7, "part": "middle"}, "10.07.27", "20.07.27"),
        ({"month": 3}, "01.03.27", "31.03.27"),
        ({"month": 2, "part": "end"}, "21.02.27", "28.02.27"),
        ({"month": 2, "part": "last week"}, "21.02.27", "28.02.27"),
        ({"month": 6, "part": "turn"}, "24.06.27", "07.07.27"),
        ({"month": 7, "part": "turn", "to_month": 8}, "25.07.27", "07.08.27"),
        ({"month": 12, "part": "turn"}, "25.12.26", "07.01.27"),
        ({"month": 6, "to_month": 7}, "01.06.27", "31.07.27"),
        ({"month": 12, "to_month": 2}, "23.12.26", "28.02.27"),
        (
            {"month": 7, "part": "week 3", "to_month": 7, "to_part": "week 4"},
            "15.07.27",
            "29.07.27",
        ),
        ({"month": 12}, "23.12.26", "31.12.26"),
        ({"first_day": date(2027, 5, 8), "last_day": date(2027, 5, 19)}, "08.05.27", "19.05.27"),
    ],
)
def test_no_date_leaves_the_time_the_user_named(when, first, last):
    note = planned(**when)
    assert days(note) == [first, last]
    query = note.flight_query()
    assert query.nights == 7
    assert note.period.holds(note.departure_date, note.return_date)
    asked = build_arguments(query, WARSAW, BARCELONA)
    leave, back = (datetime.strptime(asked[k], "%d/%m/%Y").date() for k in EDGES)
    assert (leave, back) == (note.period.first, note.period.last)


def test_long_weekends_follow_the_polish_holidays():
    runs = [f"{first:%d.%m}-{last:%d.%m}" for first, last in long_weekends()]
    assert runs[:5] == ["24.12-27.12", "01.01-03.01", "27.03-29.03", "01.05-03.05", "27.05-30.05"]
    assert resolve(When(part="long weekend", month=5, year=2028))[0].last == date(2028, 5, 3)
    # Three free days in May 2027, so they may leave on Friday evening.
    may = planned(None, month=5, part="long weekend")
    assert (days(may), may.nights, may.flex_days) == (["30.04.27", "03.05.27"], 3, 0)


def test_ordinary_weekends_take_in_saturday_and_sunday():
    """June 2027 has no public holiday."""
    note = planned(None, month=6, part="long weekend")
    query = note.flight_query()
    assert build_arguments(query, WARSAW, BARCELONA)["fly_days"] == "4,5"  # Thursday or Friday
    assert note.departure_date.weekday() in (3, 4)
    assert query.allows(date(2027, 6, 10), date(2027, 6, 13))
    assert not query.allows(date(2027, 6, 8), date(2027, 6, 11))
    first = planned(None, month=6, part="weekend 1")
    assert (first.departure_date, first.return_date) == (date(2027, 6, 4), date(2027, 6, 6))


def test_trip_longer_than_the_time_starts_in_it():
    note = planned(14, month=5, part="beginning")
    assert (note.departure_date, note.return_date) == (date(2027, 5, 1), date(2027, 5, 15))
    assert note.flex_days == 0
    assert note.flight_query().latest is None


def test_only_the_user_moves_the_trip_out_of_the_time():
    note = planned(month=9, part="second half")
    away = {"departure_date": date(2027, 9, 27), "return_date": date(2027, 10, 4)}
    with pytest.raises(ValueError, match="outside the time the user named"):
        note.updated(BriefChanges(**away))
    moved = note.updated(BriefChanges(**away, agreed="może być do 4 października"))
    assert (moved.return_date, moved.period, moved.flex_days) == (date(2027, 10, 4), None, 0)


def test_new_length_or_day():
    note = planned(None, month=9, part="second half")
    assert note.missing() == ["nights"]
    note = note.updated(BriefChanges(nights=5))
    assert (note.missing(), note.return_date <= note.period.last) == ([], True)
    chosen = note.updated(BriefChanges(departure_date=date(2027, 9, 20)))
    assert (chosen.return_date, chosen.flex_days) == (date(2027, 9, 25), 0)
    longer = chosen.updated(BriefChanges(nights=7))
    assert (longer.departure_date, longer.return_date) == (date(2027, 9, 20), date(2027, 9, 27))
    later = longer.updated(BriefChanges(return_date=date(2027, 9, 28)))
    assert (later.departure_date, later.return_date) == (date(2027, 9, 20), date(2027, 9, 28))


async def test_flights_outside_the_time_are_dropped():
    """The recorded flights are from 8 to 15 May."""
    for last_day, count in ((date(2027, 5, 15), 3), (date(2027, 5, 14), 0)):
        query = planned(6, first_day=date(2027, 5, 7), last_day=last_day).flight_query()
        kiwi = KiwiFlights(FakeTool(load("kiwi_warsaw_barcelona.json")))
        offers, _ = await kiwi.search(query, WARSAW, BARCELONA)
        assert len(offers) == count
