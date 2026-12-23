"""Return trips made of two one-way tickets, which low-cost airlines often sell cheaper."""

from collections.abc import Iterable

from app.search.schemas import FlightOffer, Ticket

# From each side, so at most 64 pairs.
BEST_EACH_WAY = 8


def pair_ways(there: Iterable[FlightOffer], back: Iterable[FlightOffer]) -> list[FlightOffer]:
    return [
        pair_tickets(a, b)
        for a in _best(there)
        for b in _best(back)
        if a.outbound[-1].arrival < b.outbound[0].departure
    ]


def _best(offers: Iterable[FlightOffer]) -> list[FlightOffer]:
    """Tiring flights go last: otherwise a few cheap ones could push out all the good ones."""
    return sorted(offers, key=lambda o: (o.tiring, o.total_price))[:BEST_EACH_WAY]


def pair_tickets(there: FlightOffer, back: FlightOffer) -> FlightOffer:
    """Two one-way flights sold separately, shown as one trip with two links."""
    return FlightOffer(
        provider=there.provider,
        seller=there.seller,
        total_price=there.total_price + back.total_price,
        currency=there.currency,
        url=there.url,
        checked_at=min(there.checked_at, back.checked_at),
        outbound=there.outbound,
        inbound=back.outbound,
        outbound_minutes=there.outbound_minutes,
        inbound_minutes=back.outbound_minutes,
        cabin_bags=there.cabin_bags,
        checked_bags=there.checked_bags,
        tickets=[
            Ticket(
                route=f"{o.outbound[0].from_airport}–{o.outbound[-1].to_airport}",
                total_price=o.total_price,
                url=o.url,
            )
            for o in (there, back)
        ],
    )
