"""Days of lessons that a family loses with a trip."""

from datetime import date

import pytest

from app.agent.school import lessons_lost, may_be_winter_break


@pytest.mark.parametrize(
    ("first", "last", "lost"),
    [
        # The calendar of the ministry for 2026/2027: lessons end on 25 June.
        ("2027-06-11", "2027-06-25", 11),
        ("2027-06-26", "2027-08-31", 0),
        ("2026-12-23", "2027-01-03", 0),
        ("2027-03-25", "2027-03-30", 0),
        ("2027-03-24", "2027-03-31", 2),
        # A long weekend with one day off school.
        ("2027-04-30", "2027-05-03", 1),
        # 1 September 2028 is a Friday, so they start on Monday.
        ("2028-09-01", "2028-09-04", 1),
        ("2026-09-01", "2026-09-01", 1),
    ],
)
def test_school_year(first, last, lost):
    assert lessons_lost(date.fromisoformat(first), date.fromisoformat(last), [9]) == lost


def test_only_children_at_school_count():
    trip = date(2027, 6, 11), date(2027, 6, 25)
    assert lessons_lost(*trip, [2, 5]) == lessons_lost(*trip, []) == 0
    assert lessons_lost(*trip, [5, 6]) == 11


def test_winter_break_depends_on_the_region():
    assert may_be_winter_break(date(2027, 2, 1), date(2027, 2, 8))
    assert not may_be_winter_break(date(2027, 3, 1), date(2027, 3, 8))
