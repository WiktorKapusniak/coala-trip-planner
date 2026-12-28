"""Towns for a night on the way, from the file."""

import pytest

from app.search.airports import distance_km
from app.search.places import Place
from app.search.towns import BALKANS, _towns, on_the_way

GDANSK = Place("Gdansk", "Poland", 54.35, 18.65)
SPLIT = Place("Split", "Croatia", 43.51, 16.44)
PORTO = Place("Porto", "Portugal", 41.15, -8.61)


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


def test_the_way_to_italy_does_not_cross_the_adriatic():
    naples = Place("Naples", "Italy", 40.85, 14.27)
    rows = on_the_way(GDANSK, naples, 2, 4)
    assert len(rows) == 4 and not {town.country for row in rows for town in row} & BALKANS


def test_no_night_at_home_or_at_the_end_and_no_two_routes_alike():
    stockholm = Place("Stockholm", "Sweden", 59.33, 18.07)
    used = {name for row in names(on_the_way(GDANSK, stockholm, 2, 4)) for name in row}
    assert used and not {"Gdańsk", "Stockholm"} & used
    warsaw, amsterdam = (
        Place("Warsaw", "Poland", 52.23, 21.01),
        Place("Amsterdam", "The Netherlands", 52.37, 4.9),
    )
    [[one], [two]] = on_the_way(warsaw, amsterdam, 1, 2)
    assert distance_km((one.latitude, one.longitude), (two.latitude, two.longitude)) >= 80


def test_without_coordinates_there_is_nothing_to_measure():
    assert on_the_way(Place("XYZ"), SPLIT, 1, 2) == []
    assert on_the_way(SPLIT, SPLIT, 1, 2) == []


def test_the_file_has_places_in_europe_with_names_of_countries():
    towns = [town for town, _ in _towns()]
    assert len(towns) > 800
    assert all(34 < t.latitude < 71 and -11 < t.longitude < 45 for t in towns)
    assert all(len(t.country) > 3 for t in towns)
    countries = {t.country for t in towns}
    assert "Belarus" not in countries and BALKANS <= countries
