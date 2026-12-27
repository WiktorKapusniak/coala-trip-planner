"""Return trips made of two one-way tickets, which low-cost airlines often sell cheaper."""

from collections.abc import Iterable

from app.search.schemas import FlightOffer, PriceSource, Ticket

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
        provider="+".join(dict.fromkeys([there.provider, back.provider])),
        seller=" i ".join(dict.fromkeys([there.seller, back.seller])),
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
        other_prices=_other_sums(there, back),
        tickets=[
            Ticket(
                route=f"{o.outbound[0].from_airport}–{o.outbound[-1].to_airport}",
                total_price=o.total_price,
                url=o.url,
                seller=o.seller,
                provider=o.provider,
                other_prices=o.other_prices,
            )
            for o in (there, back)
        ],
    )


def _other_sums(there: FlightOffer, back: FlightOffer) -> list[PriceSource]:
    """What both flights cost together at each site that sells the two of them."""
    first, second = ({p.provider: p for p in (o, *o.other_prices)} for o in (there, back))
    # The seller of both is the offer itself, not another price.
    used = {there.provider} if there.provider == back.provider else set()
    return [
        PriceSource(
            provider=name,
            seller=first[name].seller,
            total_price=first[name].total_price + second[name].total_price,
            url=first[name].url,
        )
        for name in first
        if name in second and name not in used
    ]
