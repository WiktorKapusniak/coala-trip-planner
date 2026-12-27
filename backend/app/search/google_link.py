"""A link to one chosen flight in Google Flights, with the airline's price and the bag fees.

The link from SerpApi opens only the general search. The `tfs` part is a protobuf message in base64.
Google does not document it: the field numbers below come from links that Google itself makes. If
one day it stops working, Google opens the search instead of the flight.
"""

from base64 import urlsafe_b64encode
from urllib.parse import urlencode

from app.search.schemas import Currency, FlightOffer, Segment

ADULT, CHILD = 1, 2
RETURN, ONE_WAY = 1, 2
ECONOMY = 1


def google_link(
    flight: FlightOffer, adults: int, children: int = 0, currency: Currency = "PLN"
) -> str:
    legs = [leg for leg in (flight.outbound, flight.inbound) if leg]
    message = b"".join(
        [
            _number(1, 28),
            _number(2, 2),
            *(_bytes(3, _leg(leg)) for leg in legs),
            *(_number(8, ADULT) for _ in range(adults)),
            *(_number(8, CHILD) for _ in range(children)),
            _number(9, ECONOMY),
            _number(14, 1),
            _number(19, RETURN if flight.inbound else ONE_WAY),
        ]
    )
    tfs = urlsafe_b64encode(message).decode().rstrip("=")
    params = {"tfs": tfs, "hl": "pl", "gl": "pl", "curr": currency}
    return f"https://www.google.com/travel/flights/booking?{urlencode(params)}"


def _leg(segments: list[Segment]) -> bytes:
    return b"".join(
        [
            _text(2, f"{segments[0].departure:%Y-%m-%d}"),
            *(_bytes(4, _segment(s)) for s in segments),
            _bytes(13, _number(1, 1) + _text(2, segments[0].from_airport)),
            _bytes(14, _number(1, 1) + _text(2, segments[-1].to_airport)),
        ]
    )


def _segment(segment: Segment) -> bytes:
    return b"".join(
        [
            _text(1, segment.from_airport),
            _text(2, f"{segment.departure:%Y-%m-%d}"),
            _text(3, segment.to_airport),
            _text(5, segment.flight_number[:2]),
            _text(6, segment.flight_number[2:]),
        ]
    )


def _number(field: int, value: int) -> bytes:
    return _varint(field << 3) + _varint(value)


def _text(field: int, value: str) -> bytes:
    return _bytes(field, value.encode())


def _bytes(field: int, value: bytes) -> bytes:
    return _varint(field << 3 | 2) + _varint(len(value)) + value


def _varint(value: int) -> bytes:
    """Seven bits in each byte, the lowest first. The top bit says that more follow."""
    out = bytearray()
    while value > 0x7F:
        out.append(value & 0x7F | 0x80)
        value >>= 7
    return bytes([*out, value])
