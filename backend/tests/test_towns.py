"""Towns for a night on the way, from the file."""

import pytest

from app.search.airports import distance_km
from app.search.places import Place
from app.search.towns import _towns, on_the_way

GDANSK = Place("Gdansk", "Poland", 54.35, 18.65)
SPLIT = Place("Split", "Croatia", 43.51, 16.44)
PORTO = Place("Porto", "Portugal", 41.15, -8.61)
LONDON = Place("London", "United Kingdom", 51.51, -0.13)


def names(rows) -> list[list[str]]:
    return [[town.name for town in row] for row in rows]


def test_the_way_is_cut_into_even_days_through_different_towns():
    rows = on_the_way(GDANSK, SPLIT, 2, 4)
    assert names(rows)[:2] == [["Kraków", "Budapest"], ["Wrocław", "Vienna"]]
    used = [name for row in names(rows) for name in row]
    assert len(rows) == 4 and len(set(used)) == 8
    ends = (GDANSK.latitude, GDANSK.longitude), (SPLIT.latitude, SPLIT.longitude)
    for first, second in rows:
        points = [ends[0], *((t.latitude, t.longitude) for t in (first, second)), ends[1]]
        days = [distance_km(a, b) for a, b in zip(points, points[1:], strict=False)]
        assert max(days) < distance_km(*ends) / 2


@pytest.mark.parametrize("nights", [1, 2, 3])
def test_nobody_crosses_the_channel_on_the_way_to_spain(nights):
    rows = on_the_way(GDANSK, PORTO, nights, 4)
    assert len(rows) == 4 and all(len(row) == nights for row in rows)
    assert not {town.country for row in rows for town in row} & {"United Kingdom", "Ireland"}


def test_without_coordinates_there_is_nothing_to_measure():
    assert on_the_way(Place("XYZ"), SPLIT, 1, 2) == []
    assert on_the_way(SPLIT, SPLIT, 1, 2) == []


def test_the_file_has_places_in_europe_with_names_of_countries():
    towns = [town for town, _ in _towns()]
    assert len(towns) > 800
    assert all(34 < t.latitude < 71 and -11 < t.longitude < 45 for t in towns)
    assert all(len(t.country) > 3 for t in towns)
    assert "Belarus" not in {t.country for t in towns}
    assert on_the_way(LONDON, GDANSK, 1, 1)
