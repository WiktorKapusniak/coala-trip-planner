"""Says what the extra money buys. Plain code, so a card never promises what is not there."""

from datetime import time

from app.agent.finder import (
    BEACH_WALK,
    CENTRE_WALK,
    EARLIEST,
    LATEST,
    MIN_REVIEWS,
    Pair,
    flight_gains,
    hardships,
    is_close,
    is_shared,
    returns_elsewhere,
)
from app.search.schemas import StayOffer

# A smaller difference between guest ratings means nothing.
RATING_STEP = 0.3
CLOSER = 400  # metres
LOW_RATING = 7
# They have to be at the airport two hours earlier, and there is hardly any transport before six.
EARLY_RETURN = time(8)
IN_TOWN = 3000  # more than this is another part of the city or another town


def gains(pair: Pair, cheapest: Pair) -> list[str]:
    """What is better than in the cheapest variant, in Polish, for the card."""
    found = flight_gains(pair, cheapest)
    if not pair.after or not cheapest.after:
        return found + _stay_gains(pair.stay, cheapest.stay)
    # With a tour in the middle a card has two stays, and each may be better in its own way.
    for when, mine, other in (
        ("przed wycieczką", pair.stay, cheapest.stay),
        ("po wycieczce", pair.after, cheapest.after),
    ):
        if better := _stay_gains(mine, other):
            found.append(f"{when}: {', '.join(better)}")
    return found


def cautions(pair: Pair) -> list[str]:
    """What the user should know before choosing, in Polish, for the card. The model was asked to
    say it and praised a flight at 5:45 without a word about the hour."""
    found = []
    if flight := pair.flight:
        found += [f"lot: {hardships(flight)}"] if flight.tiring else []
        if (start := flight.outbound[0].departure).time() < EARLIEST:
            found.append(f"wylot już o {start:%H:%M}")
        if not time(6) <= (landing := flight.outbound[-1].arrival).time() <= LATEST:
            found.append(f"lądowanie na miejscu o {landing:%H:%M}")
        if flight.inbound:
            if (back := flight.inbound[0].departure).time() < EARLY_RETURN:
                found.append(f"powrót o {back:%H:%M}, na lotnisku trzeba być 2 h wcześniej")
            if not time(6) <= (home := flight.inbound[-1].arrival).time() <= LATEST:
                found.append(f"lądowanie w domu o {home:%H:%M}")
        if returns_elsewhere(flight):
            found.append(f"powrót na inne lotnisko: {flight.inbound[-1].to_airport}")
    return found + list(dict.fromkeys(c for stay in pair.stays for c in _stay_cautions(stay)))


def _stay_cautions(stay: StayOffer) -> list[str]:
    found = []
    if is_shared(stay):
        found.append("hostel albo wspólne mieszkanie")
    if stay.rating is None:
        found.append("nocleg bez ocen gości")
    elif stay.rating < LOW_RATING:
        found.append(f"niska ocena gości: {_number(stay.rating)}")
    elif (stay.reviews or 0) < MIN_REVIEWS:
        found.append(f"mało opinii: {stay.reviews or 0}")
    if stay.centre_m is not None and stay.centre_m > IN_TOWN:
        found.append(f"{_metres(stay.centre_m)} od centrum w linii prostej")
    return found


def _stay_gains(mine: StayOffer, other: StayOffer) -> list[str]:
    found = []
    if is_shared(other) and not is_shared(mine):
        found.append("nocleg bez dzielenia go z obcymi")
    if mine.rating and not other.rating:
        found.append(f"nocleg z oceną {_number(mine.rating)}, a nie bez ocen")
    elif mine.rating and mine.rating - other.rating >= RATING_STEP:
        found.append(f"ocena gości {_number(mine.rating)} zamiast {_number(other.rating)}")
    if (here := mine.beach_m) is not None and (there := other.beach_m) is not None:
        if is_close(here, BEACH_WALK) and there - here >= CLOSER:
            found.append(f"{_metres(here)} do plaży zamiast {_metres(there)}")
    if (here := mine.centre_m) is not None and (there := other.centre_m) is not None:
        if is_close(here, CENTRE_WALK) and there > IN_TOWN:
            found.append(f"{_metres(here)} do centrum zamiast {_metres(there)}")
    if (mine.stars or 0) >= 3 and (mine.stars or 0) > (other.stars or 0):
        found.append(f"{mine.stars} {'gwiazdki' if mine.stars < 5 else 'gwiazdek'}")
    if mine.with_breakfast and not other.with_breakfast:
        found.append("śniadania w cenie")
    if mine.free_cancellation and not other.free_cancellation:
        found.append("bezpłatne anulowanie")
    return found


def _metres(distance: int) -> str:
    """As exact as a straight line on a map can be."""
    if distance >= 1000:
        return f"{_number(round(distance / 1000, 1))} km"
    return f"{max(50, round(distance / 50) * 50)} m"


def _number(rating: float) -> str:
    return f"{rating:g}".replace(".", ",")
