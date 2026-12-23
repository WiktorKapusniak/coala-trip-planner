import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, model_validator

Currency = Literal["PLN", "EUR", "USD", "GBP"]
PlaceName = Annotated[
    str, Field(min_length=2, max_length=100, description="City in any language, or an IATA code")
]

EARLY_MORNING = 5


class FlightQuery(BaseModel):
    origins: Annotated[list[PlaceName], Field(min_length=1, max_length=3)]
    destination: PlaceName
    departure_date: date
    return_date: date | None = None
    flex_days: int = Field(0, ge=0, le=7, description="Shift the whole trip by up to N days")
    nights_tolerance: int = Field(0, ge=0, le=7, description="Allow the stay to be N nights off")
    adults: int = Field(1, ge=1, le=8)
    children: int = Field(0, ge=0, le=7)
    cabin_bags: int = Field(0, ge=0, description="Cabin bags for the whole group")
    checked_bags: int = Field(0, ge=0, description="Checked bags for the whole group")
    max_stops: int | None = Field(None, ge=0, le=3)
    currency: Currency = "PLN"

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.departure_date < date.today():
            raise ValueError("departure_date is in the past")
        if self.return_date and self.return_date <= self.departure_date:
            raise ValueError("return_date must be after departure_date")
        # Sources take bags per adult: at most one cabin bag and two checked ones each.
        if self.cabin_bags > self.adults or self.checked_bags > 2 * self.adults:
            raise ValueError("too many bags for this number of adults")
        if self.adults + self.children > 9:
            raise ValueError("at most 9 travellers")
        return self

    @property
    def nights(self) -> int | None:
        return (self.return_date - self.departure_date).days if self.return_date else None


class StayQuery(BaseModel):
    destination: PlaceName
    check_in: date
    check_out: date
    adults: int = Field(2, ge=1, le=8)
    children_ages: Annotated[list[Annotated[int, Field(ge=0, le=17)]], Field(max_length=7)] = []
    rooms: int = Field(1, ge=1, le=6)
    min_rating: Literal["7.0", "7.5", "8.0", "8.5"] | None = None
    min_stars: int | None = Field(None, ge=1, le=5)
    max_total: int | None = Field(None, ge=1, description="Highest price for the whole stay")
    currency: Currency = "PLN"

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.check_in < date.today():
            raise ValueError("check_in is in the past")
        if self.check_out <= self.check_in:
            raise ValueError("check_out must be after check_in")
        if self.rooms > self.adults:
            raise ValueError("every room needs at least one adult")
        return self

    @property
    def nights(self) -> int:
        return (self.check_out - self.check_in).days


class TripQuery(BaseModel):
    flight: FlightQuery
    children_ages: Annotated[list[Annotated[int, Field(ge=0, le=17)]], Field(max_length=7)] = []
    rooms: int = Field(1, ge=1, le=6)
    min_rating: Literal["7.0", "7.5", "8.0", "8.5"] | None = None

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.flight.return_date is None:
            raise ValueError("a trip needs a return date")
        if len(self.children_ages) != self.flight.children:
            raise ValueError("give the age of every child")
        if self.rooms > self.flight.adults:
            raise ValueError("every room needs at least one adult")
        return self


class Segment(BaseModel):
    carrier: str
    flight_number: str
    from_airport: str
    to_airport: str
    departure: datetime  # local time at the airport
    arrival: datetime


class PriceSource(BaseModel):
    """The same product at another seller."""

    provider: str
    seller: str
    total_price: Decimal
    url: str


class OfferBase(BaseModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    provider: str
    seller: str
    total_price: Decimal = Field(description="For all travellers and the whole trip or stay")
    currency: Currency
    url: str
    checked_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    other_prices: list[PriceSource] = []


class FlightOffer(OfferBase):
    kind: Literal["flight"] = "flight"
    outbound: list[Segment]
    inbound: list[Segment] = []
    outbound_minutes: int | None = None
    inbound_minutes: int | None = None
    cabin_bags: int = 0
    checked_bags: int = 0

    @property
    def flight_key(self) -> tuple[str, ...]:
        """Identifies the same flights sold by different sites."""
        return tuple(
            f"{s.flight_number}@{s.departure:%Y-%m-%d}" for s in [*self.outbound, *self.inbound]
        )

    @property
    def dates(self) -> tuple[date, date | None]:
        """First night at the destination and the day of the flight home."""
        landing = self.outbound[-1].arrival
        # Landing at 1 a.m. still needs a bed for that night, so check-in is the day before.
        first_night = landing.date() - timedelta(days=landing.hour < EARLY_MORNING)
        back = self.inbound[0].departure.date() if self.inbound else None
        return first_night, back


class StayOffer(OfferBase):
    kind: Literal["stay"] = "stay"
    name: str
    check_in: date
    check_out: date
    stars: int | None = None
    rating: float | None = None
    reviews: int | None = None
    latitude: float | None = None
    longitude: float | None = None
    location_hint: str | None = None
    image_url: str | None = None
    amenities: list[str] = []
    conditions: list[str] = []


class TripOption(BaseModel):
    flight: FlightOffer
    stay: StayOffer
    total_price: Decimal
    currency: Currency


class FlightResults(BaseModel):
    search_id: uuid.UUID | None = None
    offers: list[FlightOffer]
    warnings: list[str] = []


class StayResults(BaseModel):
    search_id: uuid.UUID | None = None
    offers: list[StayOffer]
    price_floor_confirmed: bool = Field(
        False, description="True when the source has nothing cheaper for these criteria"
    )
    airbnb_url: str
    warnings: list[str] = []


class TripResults(BaseModel):
    search_id: uuid.UUID | None = None
    options: list[TripOption]
    airbnb_url: str
    warnings: list[str] = []


def shifted(day: date, days: int) -> date:
    return max(date.today(), day + timedelta(days=days))
