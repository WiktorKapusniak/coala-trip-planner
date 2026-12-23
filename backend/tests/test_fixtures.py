from datetime import date

import httpx
import pytest

from app.search.providers.base import ProviderError
from app.search.providers.openfootball import Fixtures, UnknownTeam

BARCELONA, ESPANYOL = "FC Barcelona", "RCD Espanyol de Barcelona"
MATCHES = [
    {"date": "2027-05-02", "team1": BARCELONA, "team2": "CA Osasuna"},
    {"date": "2027-05-02", "team1": "Elche CF", "team2": ESPANYOL},
    {"date": "2027-05-09", "time": "21:00", "team1": "Real Madrid CF", "team2": BARCELONA},
    {"date": "2027-05-16", "team1": "CA Osasuna", "team2": "Elche CF"},
    {"date": "2027-05-23", "team1": ESPANYOL, "team2": "Real Madrid CF"},
]
MAY = date(2027, 5, 1), date(2027, 5, 31)


@pytest.fixture
async def source():
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        if "2026-27/es.1" in request.url.path:
            return httpx.Response(200, json={"matches": MATCHES})
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        yield Fixtures(client), asked


async def test_matches_of_one_team(source):
    fixtures, asked = source
    found = await fixtures.search("es.1", "Barcelona", *MAY)
    assert [(m.home, m.hour) for m in found] == [(BARCELONA, None), ("Real Madrid CF", "21:00")]
    assert await fixtures.search("es.1", "FC Barcelona", date(2027, 5, 3), date(2027, 5, 5)) == []
    assert len(asked) == 1


async def test_unknown_team_lists_the_real_ones(source):
    with pytest.raises(UnknownTeam, match="CA Osasuna, Elche CF"):
        await source[0].search("es.1", "Bayern", *MAY)


async def test_season_without_a_schedule_is_an_error(source):
    with pytest.raises(ProviderError, match="not published"):
        await source[0].search("es.1", "Barcelona", date(2027, 9, 1), date(2027, 9, 5))
