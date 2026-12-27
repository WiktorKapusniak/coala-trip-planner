"""The same flights at the other sites, for the card."""

from decimal import Decimal

from pydantic import BaseModel

from app.search.google_link import google_link
from app.search.providers.serpapi import NAME as GOOGLE
from app.search.providers.serpapi import SELLER as GOOGLE_SELLER
from app.search.schemas import FlightOffer, Ticket


class OtherPrice(BaseModel):
    seller: str
    # Only when each way is bought separately, such as "WMI–BCN".
    route: str | None = None
    url: str
    # None when this site was not asked about this very flight.
    total_price: Decimal | None = None


def other_prices(flight: FlightOffer, adults: int, children: int) -> list[OtherPrice]:
    """Prices from the other sources. Google Flights is always there, at least as a link."""
    if not flight.tickets:
        return _others(flight, flight, adults, children)
    found: list[OtherPrice] = []
    known = {flight.provider}
    for ticket, leg in zip(flight.tickets, (flight.outbound, flight.inbound), strict=True):
        way = flight.model_copy(update={"outbound": leg, "inbound": []})
        # Tickets saved before they had a seller of their own were both from the one of the flight.
        sold = (
            ticket if ticket.provider else ticket.model_copy(update={"provider": flight.provider})
        )
        found += _others(sold, way, adults, children, ticket.route)
        known |= {sold.provider, *(p.provider for p in ticket.other_prices), GOOGLE}
    # A return ticket for the same flights, sold by a site that has no price for each way.
    found += [
        OtherPrice(seller=p.seller, url=p.url, total_price=p.total_price)
        for p in flight.other_prices
        if p.provider not in known
    ]
    return found


def _others(
    sold: FlightOffer | Ticket,
    flight: FlightOffer,
    adults: int,
    children: int,
    route: str | None = None,
) -> list[OtherPrice]:
    """`sold` has the prices, `flight` the planes to open in Google."""
    google = google_link(flight, adults, children, flight.currency)
    found = [
        OtherPrice(
            seller=p.seller,
            route=route,
            # The saved link may open only one of the two ways.
            url=google if p.provider == GOOGLE else p.url,
            total_price=p.total_price,
        )
        for p in sold.other_prices
    ]
    if GOOGLE not in {sold.provider, *(p.provider for p in sold.other_prices)}:
        found.append(OtherPrice(seller=GOOGLE_SELLER, route=route, url=google))
    return found
