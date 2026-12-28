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
    camping: bool = Field(False, description="Campsites for a camper instead of hotels")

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
    # Empty in tickets saved before this field: both were then from the seller of the flight.
    seller: str = ""
    provider: str = ""
    other_prices: list[PriceSource] = []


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


StayType = Literal["hotel", "aparthotel", "apartment", "guesthouse", "hostel", "resort", "campsite"]


class StayOffer(OfferBase):
    kind: Literal["stay"] = "stay"
    name: str
    # The place it was looked for in, as in the question. A route has a stay in each of them.
    city: str | None = None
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
    # A campsite: the source has no price, so it comes from the average of the country.
    price_estimated: bool = False
    # A place for a night in a camper without the showers and the rest of a campsite.
    stopover: bool = False

    @property
    def with_breakfast(self) -> bool:
        return "Ze śniadaniem" in self.conditions

    @property
    def free_cancellation(self) -> bool:
        return "Bezpłatne anulowanie" in self.conditions


RideMode = Literal["plane", "train", "bus", "ferry", "car"]
# About how much a kilometre in a straight line costs one person, in PLN. Only for putting offers
# in order when a price is missing. Nobody ever sees the result.
USUAL_PRICE: dict[RideMode, Decimal] = {
    "plane": Decimal("0.6"),
    "train": Decimal("0.5"),
    "bus": Decimal("0.25"),
    "ferry": Decimal("0.6"),
    "car": Decimal("0.6"),
}


class RideQuery(BaseModel):
    """How to get from one stop of a route to the next one on a given day."""

    start: PlaceName
    end: PlaceName
    day: date
    adults: int = Field(1, ge=1, le=8)
    children: int = Field(0, ge=0, le=7)
    # They want to drive. The time on the road is then worth an exact question.
    by_car: bool = False

    @property
    def people(self) -> int:
        return self.adults + self.children


class RideOffer(OfferBase):
    """One way to travel between two stops of a route."""

    kind: Literal["ride"] = "ride"
    mode: RideMode
    start: str
    end: str
    day: date
    minutes: int = Field(description="The whole way. A flight includes the time at airports")
    km: int | None = Field(None, description="In a straight line")
    road_km: int | None = None
    # Local times. None when the source knows only how long it takes.
    departure: datetime | None = None
    arrival: datetime | None = None
    from_place: str | None = None
    to_place: str | None = None
    changes: int | None = None
    people: int = 1
    # Nobody sells every train online. Then total_price is 0 and must never be shown as a price.
    price_known: bool = True
    # A part of the way in their own car. The RoadOffer of the trip has its cost, and here it is 0.
    in_road: bool = False

    @property
    def likely_price(self) -> Decimal:
        """To compare offers. Without a real price it is a guess that must not be shown."""
        if self.price_known:
            return self.total_price
        return (self.km or 0) * USUAL_PRICE[self.mode] * self.people

    @property
    def nights(self) -> int:
        """Nights on board. The next stay starts later by as many.

        Getting there at 1 a.m. still needs a bed for that night.
        """
        if self.departure is None or self.arrival is None:
            return 0
        slept = self.arrival - timedelta(hours=EARLY_MORNING)
        return max(0, (slept.date() - self.departure.date()).days)


Fuel = Literal["petrol", "diesel", "lpg"]
# Litres for 100 km of a family car, when nobody says what theirs burns.
USUAL_CONSUMPTION = 6.5


Vehicle = Literal["car", "camper"]


class RoadQuery(BaseModel):
    """A trip in their own car, from home through all the stops and back home, or with a car hired
    at the first stop and given back at the last one: then there is no home."""

    home: PlaceName | None = None
    stops: Annotated[list[PlaceName], Field(min_length=1)]
    # When they drive to each stop, and home. A hired car waits at the first one.
    days: list[date]
    fuel: Fuel = "petrol"
    consumption: float = Field(USUAL_CONSUMPTION, gt=0, le=40, description="Litres for 100 km")
    vehicle: Vehicle = "car"


class RoadLeg(BaseModel):
    start: str
    end: str
    day: date
    km: int
    minutes: int = Field(description="Only the driving, without stops")


class RoadFee(BaseModel):
    """A vignette, a motorway, a bridge or a ferry, for the whole trip."""

    name: str
    total_price: Decimal
    url: str | None = None


class RoadOffer(OfferBase):
    """What the car costs on the whole trip. The total is the fuel and the fees together, and the
    hire of a camper."""

    kind: Literal["road"] = "road"
    vehicle: Vehicle = "car"
    legs: list[RoadLeg]
    fuel: Fuel
    consumption: float
    litres: int
    fuel_price: Decimal
    fees: list[RoadFee] = []
    countries: list[str] = []  # in Polish
    # The first and the last leg are the way from home and back. False with a hired car.
    from_home: bool = True
    # The source could not check everything, in these countries when it says which.
    fees_missing: bool = False
    unchecked: list[str] = []
    # Only a hired camper. Nobody publishes live prices, so it is an estimate unless they gave one.
    hire_price: Decimal | None = None
    hire_days: int | None = None
    hire_estimated: bool = False

    @computed_field
    @property
    def km(self) -> int:
        return sum(leg.km for leg in self.legs)

    @computed_field
    @property
    def minutes(self) -> int:
        return sum(leg.minutes for leg in self.legs)

    @computed_field
    @property
    def fees_price(self) -> Decimal:
        return sum((fee.total_price for fee in self.fees), Decimal())


class HireQuery(BaseModel):
    """A car for the time between the flights, in local time."""

    pickup: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    dropoff: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    start: datetime
    end: datetime
    people: int = Field(2, ge=1, le=15)
    automatic: bool = False


class CarClass(BaseModel):
    """Another car for the same days."""

    name: str
    category: str
    automatic: bool
    seats: int
    total_price: Decimal
    url: str


class HireOffer(OfferBase):
    """A hired car, from an airport to an airport. The seller is the hire company."""

    kind: Literal["hire"] = "hire"
    name: str
    category: str
    automatic: bool
    electric: bool = False
    seats: int
    pickup: str
    dropoff: str
    # What the source made of the airports.
    pickup_place: str
    dropoff_place: str
    start: datetime
    end: datetime
    days: int = Field(description="Paid ones: every started 24 hours")
    # With a limit the source does not say how many kilometres.
    unlimited_km: bool = True
    # On the day of the pick-up, and whether that covers the hour. None when nobody knows.
    desk_hours: str | None = None
    desk_open: bool | None = None
    # Of the hire company at this airport, from 0 to 10.
    rating: float | None = None
    reviews: int | None = None
    # Blocked on the card of the driver, and the most they pay for a damage.
    deposit: Decimal | None = None
    excess: Decimal | None = None
    free_cancellation: bool = False
    others: list[CarClass] = []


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
    from_city: str | None = None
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
    airbnb_url: str | None = None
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
