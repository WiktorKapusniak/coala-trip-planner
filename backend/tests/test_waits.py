"""Tiring flights, nearby dates and links to the airlines."""

from datetime import date, datetime

from app.agent.finder import find_offers
from app.agent.state import BriefChanges
from app.search.airlines import airline_links
from app.search.schemas import FlightOffer, Segment, waits
from tests.test_agent_parts import BRIEF, FakeEngine, flight, stay


def segment(number: str, start: str, end: str, departure: str, arrival: str) -> Segment:
    return Segment(
        carrier=number[:2],
        flight_number=number,
        from_airport=start,
        to_airport=end,
        departure=datetime.fromisoformat(departure),
        arrival=datetime.fromisoformat(arrival),
    )


# The real flight that the first version called comfortable.
NIGHT_IN_MILAN = [
    segment("FR3279", "GDN", "BGY", "2027-05-08T23:00", "2027-05-09T01:05"),
    segment("U23753", "MXP", "BCN", "2027-05-09T06:05", "2027-05-09T07:40"),
]


def tiring(price: int) -> FlightOffer:
    """The same nights as a normal flight, but with a night and a change of airport on the way."""
    home = [
        segment("VY1", "BCN", "BGY", "2027-05-15T20:00", "2027-05-15T21:30"),
        segment("FR2", "MXP", "WAW", "2027-05-16T06:00", "2027-05-16T08:00"),
    ]
    return flight(price).model_copy(update={"inbound": home})


def test_night_and_change_of_airport_are_noticed():
    [wait] = waits(NIGHT_IN_MILAN)
    assert (wait.airport, wait.next_airport, wait.minutes) == ("BGY", "MXP", 300)
    assert wait.overnight and wait.tiring


def test_evening_wait_and_night_flight_are_fine():
    leg = [
        segment("LO1", "WAW", "DOH", "2027-05-08T17:00", "2027-05-08T23:30"),
        segment("QR2", "DOH", "BKK", "2027-05-09T02:00", "2027-05-09T12:00"),
    ]
    assert not waits(leg)[0].tiring


async def test_tiring_flight_is_skipped_with_a_reason():
    engine = FakeEngine([tiring(300), flight(500)], [stay(1000, 8.5), stay(1500, 9)])
    found = await find_offers(engine, BRIEF, print)
    assert not any(f.tiring for f in found.flights)
    assert found.suggestions["cheapest"].total == 1500
    [warning] = found.warnings
    assert "200 zł" in warning and "noc na lotnisku BGY i zmianę lotniska BGY–MXP" in warning


async def test_user_can_accept_a_tiring_flight():
    engine = FakeEngine([tiring(300), flight(500)], [stay(1000, 8.5), stay(1500, 9)])
    brief = BRIEF.updated(BriefChanges(accept_tiring=True))
    found = await find_offers(engine, brief, print)
    assert found.suggestions["cheapest"].flight.tiring
    assert not found.suggestions["comfortable"].flight.tiring


async def test_only_tiring_flights_give_one_variant_and_other_dates():
    better = flight(400, start=date(2027, 5, 9), end=date(2027, 5, 16))
    engine = FakeEngine([tiring(300)], [stay(1000, 8.5), stay(1500, 9)], nearby=[better])
    found = await find_offers(engine, BRIEF, print)
    assert list(found.suggestions) == ["cheapest"]
    assert [f.total_price for f in found.nearby] == [400]


async def test_nearby_dates_are_shown_only_when_clearly_cheaper():
    later = {"start": date(2027, 5, 9), "end": date(2027, 5, 16)}
    for price, shown in ((450, 1), (480, 0)):
        engine = FakeEngine([flight(500)], [stay(1000, 9)], nearby=[flight(price, **later)])
        assert len((await find_offers(engine, BRIEF, print)).nearby) == shown


def test_airline_links():
    offer = flight(500)
    offer.outbound = [segment("W61775", "GDN", "BCN", "2027-05-01T18:35", "2027-05-01T21:40")]
    offer.inbound = [segment("FR333", "BCN", "GDN", "2027-05-05T17:20", "2027-05-05T20:30")]
    wizz, ryanair = airline_links(offer, 2, [13, 5])
    assert wizz.url.endswith("/select-flight/GDN/BCN/2027-05-01/null/2/2/0/null")
    assert "teens=1&children=1" in ryanair.url and "isReturn=false" in ryanair.url

    offer.outbound = [segment("FR332", "GDN", "BCN", "2027-05-01T06:35", "2027-05-01T09:40")]
    [both] = airline_links(offer, 2, [])
    assert "dateOut=2027-05-01&dateIn=2027-05-05&isReturn=true" in both.url
    assert airline_links(flight(500), 2, []) == []
