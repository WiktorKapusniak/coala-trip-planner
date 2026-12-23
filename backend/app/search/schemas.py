import uuid
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, computed_field, model_validator

Currency = Literal["PLN", "EUR", "USD", "GBP"]
PlaceName = Annotated[
    str, Field(min_length=2, max_length=100, description="City in any language, or an IATA code")
]

EARLY_MORNING = 5
# Waiting for this long between midnight and 5 a.m. means a night at the airport.
LOST_NIGHT = timedelta(hours=3)


class FlightQuery(BaseModel):
    origins: Annotated[list[PlaceName], Field(min_length=1, max_length=3)]
    destination: PlaceName
    departure_date: date
    return_date: date | None = None
    flex_days: int = Field(0, ge=0, le=190, description="Shift the whole trip by up to N days")
    earliest: date | None = Field(None, description="Never leave before this day")
    latest: date | None = Field(None, description="Never fly back after this day")
    start_weekdays: list[Annotated[int, Field(ge=0, le=6)]] = Field(
        [], description="Leave only on these days of the week, Monday is 0"
    )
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

    def allows(self, start: date, end: date | None) -> bool:
        if self.earliest and start < self.earliest:
            return False
        if self.latest and (end or start) > self.latest:
            return False
        return not self.start_weekdays or start.weekday() in self.start_weekdays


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


class Wait(BaseModel):
    """The time between two flights of one journey."""

    airport: str
    next_airport: str
    minutes: int
    overnight: bool

    @property
    def tiring(self) -> bool:
        return self.overnight or self.airport != self.next_airport


class PriceSource(BaseModel):
    """The same product at another seller."""

    provider: str
    seller: str
    total_price: Decimal
    url: str


class Ticket(BaseModel):
    """One of two one-way tickets that together make a return trip."""

    route: str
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
    # Filled only when each way is bought separately.
    tickets: list[Ticket] = []
    outbound_minutes: int | None = None
    inbound_minutes: int | None = None
    cabin_bags: int = 0
    checked_bags: int = 0

    @computed_field
    @property
    def outbound_waits(self) -> list[Wait]:
        return waits(self.outbound)

    @computed_field
    @property
    def inbound_waits(self) -> list[Wait]:
        return waits(self.inbound)

    @property
    def tiring(self) -> bool:
        """A night at the airport, or a ride to another airport between flights."""
        return any(w.tiring for w in [*self.outbound_waits, *self.inbound_waits])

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


StayType = Literal["hotel", "aparthotel", "apartment", "guesthouse", "hostel", "resort"]


class StayOffer(OfferBase):
    kind: Literal["stay"] = "stay"
    name: str
    # None when the source does not say.
    stay_type: StayType | None = None
    check_in: date
    check_out: date
    stars: int | None = None
    rating: float | None = None
    reviews: int | None = None
    latitude: float | None = None
    longitude: float | None = None
    location_hint: str | None = None
    # Metres in a straight line. To a beach only when the user cares about it.
    centre_m: int | None = None
    beach_m: int | None = None
    image_url: str | None = None
    amenities: list[str] = []
    conditions: list[str] = []

    @property
    def with_breakfast(self) -> bool:
        return "Ze śniadaniem" in self.conditions

    @property
    def free_cancellation(self) -> bool:
        return "Bezpłatne anulowanie" in self.conditions


class TourQuery(BaseModel):
    """Guided tours and activities in one city, from an hour long to a few days."""

    destination: PlaceName
    wish: Annotated[str, Field(min_length=3, max_length=100)]
    start: date
    end: date
    adults: int = Field(2, ge=1, le=8)
    children_ages: Annotated[list[Annotated[int, Field(ge=0, le=17)]], Field(max_length=7)] = []
    min_days: int = Field(1, ge=1, le=21)
    max_days: int = Field(1, ge=1, le=21)

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.start < date.today():
            raise ValueError("start is in the past")
        if self.end < self.start:
            raise ValueError("end must not be before start")
        if self.max_days < self.min_days:
            raise ValueError("max_days must not be smaller than min_days")
        return self

    @property
    def people(self) -> int:
        return self.adults + len(self.children_ages)


class Departure(BaseModel):
    day: date
    price_per_person: Decimal


class TourDay(BaseModel):
    title: str
    summary: str | None = None
    meals: str | None = None


class TourOffer(OfferBase):
    """The total is the price of one person times the group, with children as adults."""

    kind: Literal["tour"] = "tour"
    code: str = Field(description="How the source calls this tour")
    name: str
    people: int
    price_per_person: Decimal = Field(description="The cheapest option, the real one can cost more")
    original_price: Decimal | None = Field(None, description="Before changing the currency")
    original_currency: Currency | None = None
    minutes: int | None = None
    days: int = 1
    starts_in: str | None = None
    starts_elsewhere: bool = Field(False, description="Not in the city they asked about")
    # Some private tours cost the same for the whole group, and the source does not say which.
    private: bool = False
    rating: float | None = Field(None, description="Out of 5")
    reviews: int | None = None
    included: list[str] = []
    excluded: list[str] = Field([], description="Not in the price, in the words of the organiser")
    meeting_point: str | None = None
    pickup: bool = False
    free_cancellation: bool = False
    min_age: int | None = None
    image_url: str | None = None
    # Empty when the source does not list the days, which means asking on its page.
    departures: list[Departure] = []
    itinerary: list[TourDay] = []

    @property
    def nights(self) -> int:
        return self.days - 1

    def total_on(self, day: date) -> Decimal:
        """The price for everybody when the tour starts on this day."""
        price = next((d.price_per_person for d in self.departures if d.day == day), None)
        return price * self.people if price is not None else self.total_price


class CityFlight(BaseModel):
    """A city found while looking around, with the cheapest flight. None means going by car."""

    city: str
    country: str | None
    from_country: str | None = None
    flight: FlightOffer | None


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


class TourResults(BaseModel):
    offers: list[TourOffer]
    warnings: list[str] = []


class TripResults(BaseModel):
    search_id: uuid.UUID | None = None
    options: list[TripOption]
    airbnb_url: str
    warnings: list[str] = []


def waits(leg: list[Segment]) -> list[Wait]:
    return [
        Wait(
            airport=before.to_airport,
            next_airport=after.from_airport,
            minutes=int((after.departure - before.arrival).total_seconds() // 60),
            overnight=_night_time(before.arrival, after.departure) >= LOST_NIGHT,
        )
        for before, after in zip(leg, leg[1:], strict=False)
    ]


def _night_time(start: datetime, end: datetime) -> timedelta:
    """How much of the time between two moments falls between midnight and 5 a.m."""
    total = timedelta()
    midnight = datetime.combine(start.date(), time())
    while midnight < end:
        morning = midnight + timedelta(hours=EARLY_MORNING)
        total += max(timedelta(), min(end, morning) - max(start, midnight))
        midnight += timedelta(days=1)
    return total


def shifted(day: date, days: int) -> date:
    return max(date.today(), day + timedelta(days=days))
