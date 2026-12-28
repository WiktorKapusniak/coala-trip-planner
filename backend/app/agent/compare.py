"""Says what the extra money buys. Plain code, so a card never promises what is not there."""

from datetime import time
from itertools import chain, pairwise

from app.agent.finder import (
    BEACH_WALK,
    CENTRE_WALK,
    EARLIEST,
    LATEST,
    MIN_REVIEWS,
    Pair,
    flight_gains,
    is_close,
    is_shared,
    ride_gains,
)
from app.agent.route import EARLY, LATE, LONG_DAY
from app.search.schemas import FlightOffer, HireOffer, RideOffer, RoadLeg, StayOffer

# A smaller difference between guest ratings means nothing.
RATING_STEP = 0.3
CLOSER = 400  # metres
LOW_RATING = 7
# PLN for a person and a night. A bed for less is more often a mistake of the source.
ONE_BED = 40
# Airlines that sell no change between two flights, so each flight is a ticket of its own.
# The names under which they fly, by the group.
ALONE = {
    "ryanair": "ryanair",
    "buzz": "ryanair",
    "lauda": "ryanair",
    "wizz": "wizz",
    "easyjet": "easyjet",
    "jet2": "jet2",
    "volotea": "volotea",
}
# They have to be at the airport two hours earlier, and there is hardly any transport before six.
EARLY_RETURN = time(8)
SEATS = 5
# PLN blocked on a credit card. Many cards have a lower limit.
BIG_DEPOSIT = 5000
DESK_OPEN, DESK_CLOSED = time(7), time(22)
IN_TOWN = 3000  # more than this is another part of the city or another town


def gains(pair: Pair, cheapest: Pair) -> list[str]:
    """What is better than in the cheapest variant, in Polish, for the card."""
    found = flight_gains(pair, cheapest)
    if pair.more:
        return found + ride_gains(pair, cheapest) + _route_gains(pair, cheapest)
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


def _route_gains(pair: Pair, cheapest: Pair) -> list[str]:
    """Four hotels compared one by one would fill the card, so only what is true for the route."""
    found = []
    shared, mine_shared = (sum(map(is_shared, p.stays)) for p in (cheapest, pair))
    if shared > mine_shared == 0:
        found.append("noclegi bez dzielenia ich z obcymi")
    if any(s.stopover for s in cheapest.stays) and not any(s.stopover for s in pair.stays):
        found.append("kempingi z zapleczem zamiast postojów")
    if (mine := _starred(pair)) > _starred(cheapest):
        found.append(f"kempingi z 4 lub 5 gwiazdkami: {mine}")
    mine, other = _average_rating(pair), _average_rating(cheapest)
    if mine and other and mine - other >= RATING_STEP:
        found.append(f"średnia ocena noclegów {_number(mine)} zamiast {_number(other)}")
    elif mine and other is None:
        found.append(f"średnia ocena noclegów {_number(mine)}, a w najtańszym jest nocleg bez ocen")
    for text, test in (
        ("śniadania w cenie", lambda s: s.with_breakfast),
        ("bezpłatne anulowanie", lambda s: s.free_cancellation),
    ):
        if all(map(test, pair.stays)) and not all(map(test, cheapest.stays)):
            found.append(f"{text} we wszystkich noclegach")
    return found


def _starred(pair: Pair) -> int:
    """Only campsites: the stars of hotels say less than what guests think of them."""
    return sum(s.stay_type == "campsite" and (s.stars or 0) >= 4 for s in pair.stays)


def _average_rating(pair: Pair) -> float | None:
    rated = [s.rating for s in pair.stays if s.rating]
    return round(sum(rated) / len(rated), 1) if len(rated) == len(pair.stays) else None


def cautions(pair: Pair, people: int = 1) -> list[str]:
    """What the user should know before choosing, in Polish, for the card. The model was asked to
    say it and praised a flight at 5:45 without a word about the hour. The card itself shows long
    waits, another airport and the distance to the centre."""
    found = []
    if flight := pair.flight:
        if (start := flight.outbound[0].departure).time() < EARLIEST:
            found.append(f"wylot już o {start:%H:%M}")
        if not time(6) <= (landing := flight.outbound[-1].arrival).time() <= LATEST:
            found.append(f"lądowanie na miejscu o {landing:%H:%M}")
        if flight.inbound:
            if (back := flight.inbound[0].departure).time() < EARLY_RETURN:
                found.append(f"powrót o {back:%H:%M}, na lotnisku trzeba być 2 h wcześniej")
            if not time(6) <= (home := flight.inbound[-1].arrival).time() <= LATEST:
                found.append(f"lądowanie w domu o {home:%H:%M}")
        found += dict.fromkeys(own_changes(flight))
    if pair.hire:
        found += _hire_cautions(pair.hire)
    if pair.road:
        if pair.road.hire_estimated or any(stay.price_estimated for stay in pair.stays):
            what = ["wynajem kampera"] if pair.road.hire_estimated else []
            what += ["kempingi"] if any(stay.price_estimated for stay in pair.stays) else []
            found.append(f"szacunek, nie oferta: {' i '.join(what)}")
        if pair.road.from_home and pair.road.vehicle == "car" and people > SEATS:
            found.append(f"koszt drogi dla jednego auta, a jedzie {people} osób")
        # The way back is mostly the same, and one line about it is enough.
        found += dict.fromkeys(_long_drive(leg) for leg in pair.road.legs if leg.minutes > LONG_DAY)
    if pair.more:
        rides = [ride for ride in pair.rides if not ride.in_road]
        found += [text for ride in rides for text in _ride_cautions(ride)]
        stays = ((_town(s.city or s.name), stay_cautions(s, people)) for s in pair.stays)
        # A loop sleeps in the same town twice, often in the same hotel.
        told = (f"{town}: {', '.join(told)}" for town, told in stays if told)
        return found + list(dict.fromkeys(told))
    told = (c for stay in pair.stays for c in stay_cautions(stay, people))
    return found + list(dict.fromkeys(told))


def own_changes(flight: FlightOffer) -> list[str]:
    """Changes that nobody answers for: after a late first flight the second one is lost, and the
    bags have to be checked in again. No source says it, but the airlines do."""
    found = []
    for a, b in chain(pairwise(flight.outbound), pairwise(flight.inbound)):
        one, other = _low_cost(a.carrier), _low_cost(b.carrier)
        if one != other:
            found.append(
                f"{a.to_airport}: przesiadka na własne ryzyko, {a.carrier} i {b.carrier} to osobne "
                "bilety"
            )
        elif one or (a.carrier != b.carrier and "kiwi" in flight.provider):
            both = a.carrier if a.carrier == b.carrier else f"{a.carrier} i {b.carrier}"
            found.append(f"{a.to_airport}: przesiadka {both}, sprawdź, czy to jeden bilet")
    return found


def _low_cost(carrier: str) -> str | None:
    return next((group for name, group in ALONE.items() if name in carrier.lower()), None)


def _hire_cautions(hire: HireOffer) -> list[str]:
    found = []
    if hire.electric:
        found.append("auto elektryczne, koszt ładowania poza sumą")
    if hire.deposit and hire.deposit >= BIG_DEPOSIT:
        found.append(f"kaucja za auto {hire.deposit:.0f} zł na karcie kredytowej")
    if hire.desk_open is False:
        found.append(f"odbiór auta o {hire.start:%H:%M}, a wypożyczalnia działa {hire.desk_hours}")
    elif hire.desk_open is None and not DESK_OPEN <= hire.start.time() <= DESK_CLOSED:
        found.append(f"odbiór auta o {hire.start:%H:%M}, sprawdź godziny wypożyczalni")
    if not hire.unlimited_km:
        found.append("auto z limitem kilometrów, sprawdź go u sprzedawcy")
    return found


def _long_drive(leg: RoadLeg) -> str:
    ends = " – ".join(sorted((_town(leg.start), _town(leg.end))))
    return f"{ends}: {leg.minutes // 60} h jazdy, przyda się nocleg po drodze"


def _ride_cautions(ride: RideOffer) -> list[str]:
    found, way = [], f"{_town(ride.start)} – {_town(ride.end)}"
    if ride.nights:
        found.append(f"{way}: noc w drodze")
    elif ride.minutes > LONG_DAY:
        found.append(f"{way}: {ride.minutes // 60} h w drodze")
    if ride.departure and ride.departure.time() < EARLY:
        found.append(f"{way}: wyjazd już o {ride.departure:%H:%M}")
    if ride.arrival and not time(5) <= ride.arrival.time() <= LATE:
        found.append(f"{way}: przyjazd o {ride.arrival:%H:%M}")
    return found


def _town(city: str) -> str:
    return city.split(",")[0]


def stay_cautions(stay: StayOffer, people: int) -> list[str]:
    if stay.stay_type == "campsite":
        return []
    found = []
    nights = (stay.check_out - stay.check_in).days or 1
    cheap = people > 1 and stay.total_price / nights / people < ONE_BED
    if is_shared(stay):
        found.append("hostel albo wspólne mieszkanie")
        # A price for one bed looks the same for two people and for four.
        if cheap:
            found.append("bardzo niska cena, sprawdź, czy nie jest za jedno łóżko")
    elif cheap:
        found.append("bardzo niska cena noclegu, sprawdź, czy jest za wszystkich i za cały pobyt")
    if stay.rating is None:
        found.append("nocleg bez ocen gości")
    elif stay.rating < LOW_RATING:
        found.append(f"niska ocena gości: {_number(stay.rating)}")
    elif (stay.reviews or 0) < MIN_REVIEWS:
        found.append(f"mało opinii: {stay.reviews or 0}")
    return found


def _stay_gains(mine: StayOffer, other: StayOffer) -> list[str]:
    found = []
    if is_shared(other) and not is_shared(mine):
        found.append("nocleg bez dzielenia go z obcymi")
    if other.stopover and not mine.stopover:
        found.append("kemping z zapleczem zamiast postoju")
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
