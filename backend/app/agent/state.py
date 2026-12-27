import uuid
from datetime import date, timedelta
from typing import Annotated, Any, Literal, NotRequired, Self

from langchain.agents import AgentState
from pydantic import BaseModel, Field

from app.agent.period import Period, When, resolve, weekend_starts
from app.search.places import plain
from app.search.schemas import (
    USUAL_CONSUMPTION,
    FlightQuery,
    Fuel,
    PlaceName,
    RideMode,
    StayQuery,
)

Rating = Literal["7.0", "7.5", "8.0", "8.5"]
Near = Literal["beach", "centre"]
Age = Annotated[int, Field(ge=0, le=17)]
HiredCar = Literal["no", "any", "automatic"]
Transport = Literal["plane", "car", "camper", "own"]
# Litres for 100 km, when they name only the fuel.
CONSUMPTION: dict[Fuel, float] = {"petrol": USUAL_CONSUMPTION, "diesel": 5.5, "lpg": 9.0}
# Almost all campers burn diesel.
CAMPER_CONSUMPTION = 11.0


class Rejected(BaseModel):
    place: str = Field(max_length=60, description="In Polish: a city or a whole country")
    why: str | None = Field(None, max_length=120, description="The reason, if they gave one")


class LongTour(BaseModel):
    """A tour of a few days. They sleep on it, so it replaces some nights at the destination."""

    number: str
    offer_id: uuid.UUID
    name: str
    days: int
    extra: str | None = None


class Stop(BaseModel):
    """One place of a route, in the order of travelling."""

    city: PlaceName = Field(description="A city, basic form of the name with the country")
    nights: int = Field(ge=1, le=30)
    by: RideMode | None = Field(
        None,
        description="How they get there from the stop before. Only when the user wants it, or when "
        "the ride is worth the trip itself, such as the train from Oslo to Bergen",
    )


class Car(BaseModel):
    """What they drive. The cost of the way depends on it."""

    fuel: Fuel = "petrol"
    consumption: float | None = Field(
        None, ge=2, le=30, description="Litres for 100 km, only when they say it"
    )

    @property
    def litres(self) -> float:
        return self.consumption or CONSUMPTION[self.fuel]


class Camper(BaseModel):
    """A camper for a trip from home. The hire is an estimate until they have an offer."""

    hired: bool = Field(True, description="False when it is their own")
    consumption: float | None = Field(
        None, ge=4, le=40, description="Litres of diesel for 100 km, only when they say it"
    )
    price_per_day: int | None = Field(
        None, ge=1, le=10_000, description="PLN for a day of the hire, only from an offer they have"
    )

    @property
    def litres(self) -> float:
        return self.consumption or CAMPER_CONSUMPTION


class TripBrief(BaseModel):
    """The trip note: everything known so far about the trip being planned.

    Searches read it instead of trusting the model to repeat every detail in each question.
    """

    # By car or camper the code adds the way from home and back. "own" is a train or a coach they
    # arrange themselves: then only the stays are looked for.
    transport: Transport = "plane"
    car: Car | None = None
    # Only by camper. They sleep in it, so campsites take the place of hotels.
    camper: Camper | None = None
    # Only when they fly: a car hired at the airport for the whole stay.
    hired_car: HiredCar = "no"
    # Where they fly from, or home for a trip by car.
    origins: list[PlaceName] = []
    destination: PlaceName | None = None
    # A trip through several places. They land in the first one, which is also the destination
    # above, and fly home from the last one.
    route: list[Stop] = []
    # How they agree to travel between the stops. Empty means anything but a car.
    ride_modes: list[RideMode] = []
    departure_date: date | None = None
    return_date: date | None = None
    # The loose time the user named and how long they want to stay. The code picks the dates
    # above in the middle of it, and flex_days so that the trip never leaves it.
    period: Period | None = None
    nights: int | None = None
    flex_days: int = 0
    adults: int | None = None
    children_ages: list[Age] = []
    rooms: int = 1
    cabin_bags: int = 0
    checked_bags: int = 0
    max_stops: int | None = None
    accept_tiring: bool = False
    min_rating: Rating | None = None
    min_stars: int | None = None
    near: list[Near] = []
    budget: int | None = None
    budget_per_person: bool = False
    style: str | None = None
    rejected: list[Rejected] = []
    # Written only by code, when the user adds such a tour.
    tour: LongTour | None = None

    @property
    def needs_home(self) -> bool:
        return self.transport != "own"

    @property
    def by_road(self) -> bool:
        return self.transport in ("car", "camper")

    @property
    def rents_car(self) -> bool:
        return self.transport == "plane" and self.hired_car != "no"

    @property
    def car_or_usual(self) -> Car:
        return self.car or Car()

    @property
    def camper_or_usual(self) -> Camper:
        return self.camper or Camper()

    def total_budget(self) -> int | None:
        """The limit for the whole group, also when the user gave one for each person."""
        if self.budget is None or not self.budget_per_person:
            return self.budget
        return self.budget * ((self.adults or 1) + len(self.children_ages))

    def missing(self) -> list[str]:
        """What we still have to ask about before a search makes sense."""
        dates = ["departure_date", "return_date"] if self.period is None else ["nights"]
        needed = ["destination", *(dates if not self.return_date else []), "adults"]
        if self.needs_home:
            needed.insert(0, "origins")
        return [name for name in needed if not getattr(self, name)]

    def check(self) -> None:
        """Raises ValueError for past dates and for a complete note that makes no sense."""
        for day in (self.departure_date, self.return_date):
            if day and day < date.today():
                raise ValueError(
                    f"{day} is in the past. Without a year from the user, use the next such day"
                )
        if self.missing():
            return
        if self.transport == "plane":
            self.flight_query()
        self.stay_query(self.departure_date, self.return_date)

    def flight_query(self) -> FlightQuery:
        limits: dict[str, Any] = {}
        if self.period and self.flex_days:
            limits = {"earliest": self.period.first, "latest": self.period.last}
            if self.period.weekend:
                nights = (self.return_date - self.departure_date).days
                limits["start_weekdays"] = weekend_starts(nights)
        return FlightQuery(
            **limits,
            origins=self.origins,
            destination=self.destination,
            departure_date=self.departure_date,
            return_date=self.return_date,
            flex_days=self.flex_days,
            adults=self.adults,
            children=len(self.children_ages),
            cabin_bags=self.cabin_bags,
            checked_bags=self.checked_bags,
            max_stops=self.max_stops,
        )

    def stay_query(
        self,
        check_in: date,
        check_out: date,
        min_rating: Rating | None = None,
        min_stars: int | None = None,
    ) -> StayQuery:
        if self.transport == "camper":
            # Nobody rates campsites in our sources.
            return StayQuery(
                destination=self.destination,
                check_in=check_in,
                check_out=check_out,
                adults=self.adults,
                children_ages=self.children_ages,
                camping=True,
            )
        return StayQuery(
            destination=self.destination,
            check_in=check_in,
            check_out=check_out,
            adults=self.adults,
            children_ages=self.children_ages,
            rooms=self.rooms,
            min_rating=max(filter(None, [min_rating, self.min_rating]), default=None),
            min_stars=max(filter(None, [min_stars, self.min_stars]), default=None),
        )

    def updated(self, changes: "BriefChanges") -> Self:
        fresh = changes.model_dump(exclude=NOT_IN_NOTE, exclude_none=True)
        kept = {k: v for k, v in self.model_dump().items() if k not in changes.forget}
        note = type(self).model_validate(kept | fresh | self._new_dates(changes))
        note._settle_route(changes, self)
        known = {plain(r.place) for r in note.rejected}
        note.rejected += [r for r in changes.reject or [] if plain(r.place) not in known]
        if note.group_and_dates() != self.group_and_dates():
            note.tour = None
        if changes.route:  # They want these places now, whatever they said before.
            wanted = [stop.city for stop in changes.route]
            note.rejected = [
                r for r in note.rejected if not any(_is_part(r.place, city) for city in wanted)
            ]
        if note.destination and note.has_rejected(note.destination):
            if changes.destination:  # They changed their mind and want it after all.
                note.rejected = [
                    r for r in note.rejected if not _is_part(r.place, note.destination)
                ]
            else:
                note.destination = None
        if any(note.has_rejected(stop.city) for stop in note.route):
            note.route, note.destination = [], None
        return note

    def _settle_route(self, changes: "BriefChanges", before: "TripBrief") -> None:
        """Keeps the first stop, the nights of the stops and the dates in line with each other."""
        if not changes.route and changes.destination and changes.destination != before.destination:
            self.route = []
        if not self.route:
            return
        self.destination = self.route[0].city
        if len(self.route) == 1:
            self.route = []
            return
        if self.departure_date and self.return_date:
            wanted = (self.return_date - self.departure_date).days
        else:
            wanted = self.nights or sum(stop.nights for stop in self.route)
        self.route = with_nights(self.route, wanted)

    def _new_dates(self, changes: "BriefChanges") -> dict[str, Any]:
        """The model writes what the user said, and the days are counted here."""
        start, end = changes.departure_date, changes.return_date
        exact = self.period is None and self.departure_date and self.return_date
        if changes.route and not (end or changes.nights or (exact and not start)):
            # The stops say how long the trip is, unless the user has said it in another way.
            total = sum(stop.nights for stop in changes.route)
            if total != self.nights:
                changes = changes.model_copy(update={"nights": total})
        if not (start or end or changes.when or changes.nights):
            return {}
        period, nights = self.period, changes.nights or self.nights
        if changes.when:
            period, usual = resolve(changes.when)
            # A weekend after a week in July does not mean a weekend of seven nights.
            nights = changes.nights or usual or self.nights or self._length()
        elif self.departure_date and self.nights is None and not (start or end):
            start = self.departure_date  # They gave exact days, so only the length changes.
        if start or end:
            return self._exact(start, end, nights, period, changes.agreed)
        if not (period and nights):
            known = {"departure_date": None, "return_date": None, "flex_days": 0}
            return known | {"period": period, "nights": nights}
        start, end, flex = period.fit(nights)
        known = {"departure_date": start, "return_date": end, "flex_days": flex}
        return known | {"period": period, "nights": nights}

    def _exact(
        self,
        start: date | None,
        end: date | None,
        nights: int | None,
        period: Period | None,
        agreed: str | None,
    ) -> dict[str, Any]:
        if nights:
            start = start or end - timedelta(days=nights)
            end = end or start + timedelta(days=nights)
        start, end = start or self.departure_date, end or self.return_date
        if (start, end, 0) == (self.departure_date, self.return_date, self.flex_days):
            return {}
        if period and start and end and not period.holds(start, end):
            if not agreed:
                raise ValueError(
                    f"{start} to {end} is outside the time the user named, {period.first} to "
                    f"{period.last}. Propose these dates first and ask if they agree"
                )
            period = None
        known = {"departure_date": start, "return_date": end, "flex_days": 0}
        return known | {"period": period, "nights": None if start and end else nights}

    def _length(self) -> int | None:
        if self.departure_date and self.return_date:
            return (self.return_date - self.departure_date).days
        return None

    def group_and_dates(self) -> dict[str, Any]:
        """Tours are found and priced for these, so any change makes the old ones useless."""
        return self.model_dump(
            include={
                "destination",
                "route",
                "departure_date",
                "return_date",
                "adults",
                "children_ages",
            }
        )

    def has_rejected(self, name: str) -> bool:
        """`name` is like "Rzym, Włochy", and turning down Italy turns down Rome too."""
        return any(_is_part(r.place, name) for r in self.rejected)


def with_nights(route: list[Stop], wanted: int) -> list[Stop]:
    """The same stops for a longer or shorter trip. The shortest stay grows, the longest shrinks."""
    if wanted < len(route):
        raise ValueError(f"{len(route)} stops need at least {len(route)} nights, not {wanted}")
    nights = [stop.nights for stop in route]
    while (missing := wanted - sum(nights)) != 0:
        if missing > 0:
            nights[nights.index(min(nights))] += 1
        else:
            nights[nights.index(max(nights))] -= 1
    return [s.model_copy(update={"nights": n}) for s, n in zip(route, nights, strict=True)]


def _is_part(place: str, name: str) -> bool:
    return plain(place) in {plain(name), *(plain(part) for part in name.split(","))}


# What the model sends besides the values of the note.
NOT_IN_NOTE = {
    "forget", "reject", "when", "nights", "agreed", "departure_date", "return_date"
}  # fmt: skip


class BriefChanges(BaseModel):
    """What the model may write down. A field left out keeps its value."""

    transport: Transport | None = Field(
        None,
        description="'car' when they drive their own car all the way: the code then adds the way "
        "from home, the fuel and the tolls. 'own' only when they say that they arrange a train or "
        "a coach themselves and need just a stay: a cheap trip is not a reason. 'plane' also when "
        "they hire a car on the spot. 'camper' when they sleep in a camper or a motorhome, their "
        "own or hired near home: then the stays are campsites",
    )
    hired_car: HiredCar | None = Field(
        None,
        description="'any' when they fly and want to hire a car there for the whole stay, "
        "'automatic' when they drive only an automatic. 'no' when they give the car up",
    )
    camper: Camper | None = Field(
        None, description="What they say about the camper. Always the whole of it"
    )
    car: Car | None = Field(
        None, description="Their own car, when they say what it burns. Always the whole of it"
    )
    origins: list[PlaceName] | None = Field(
        None,
        min_length=1,
        max_length=3,
        description="Cities they can fly from, or the one they drive from, basic form of the name: "
        "Warszawa, not Warszawy. "
        "For one exact airport its code, such as WMI",
    )
    destination: PlaceName | None = Field(
        None,
        description="One city the user chose, basic form of the name. If it can be mistaken, add "
        "the country: Kos, Grecja. An island with one airport is fine: Teneryfa. Never a country "
        "or a region. Wishes go in style. A trip through several cities goes in route instead",
    )
    route: list[Stop] | None = Field(
        None,
        max_length=8,
        description="Two or more stops when they travel through several places, or fly home from "
        "another city than they landed in. They land in the first one and fly home from the last "
        "one. Always the whole list, [] when they want only one place after all. The nights add up "
        "to the length of the trip, so to make it longer send nights or return_date as well",
    )
    ride_modes: list[RideMode] | None = Field(
        None,
        description="Only when the user limits how they travel between the stops: only trains, no "
        "planes. Not for a car on the whole trip: that is transport or hired_car. [] for "
        "anything",
    )
    departure_date: date | None = Field(
        None,
        description="Only a day the user gave or agreed to. Any looser time goes in when",
    )
    return_date: date | None = Field(
        None, description="Only a day the user gave or agreed to. The length of stay goes in nights"
    )
    when: When | None = Field(
        None,
        description="A loose time, such as in March, the middle of July or a long weekend. The "
        "code finds the cheapest days in it. A new one replaces the old one",
    )
    nights: int | None = Field(
        None, ge=1, le=60, description="How long they stay. A week is 7. Only from the user"
    )
    agreed: str | None = Field(
        None,
        description="Only with dates outside the time the user named before: the words from "
        "their last message that name these dates or agree to them, copied exactly",
    )
    adults: int | None = Field(None, ge=1, le=8)
    children_ages: list[Age] | None = Field(None, max_length=7)
    rooms: int | None = Field(None, ge=1, le=6)
    cabin_bags: int | None = Field(
        None, ge=0, le=8, description="Larger cabin bags, for the whole group"
    )
    checked_bags: int | None = Field(None, ge=0, le=16, description="For the whole group")
    max_stops: int | None = Field(None, ge=0, le=3, description="0 means direct flights only")
    accept_tiring: bool | None = Field(
        None,
        description="true only if the user agrees to a night at an airport or to changing airports",
    )
    min_rating: Rating | None = Field(
        None,
        description="Lowest guest rating of the stay. 8.0 when they only say that it has to be "
        "nice or good",
    )
    min_stars: int | None = Field(None, ge=1, le=5, description="Lowest hotel standard")
    near: list[Near] | None = Field(
        None,
        description="What the stay should be close to. beach when they come to lie on it or ask "
        "for it, centre when they come for the city. [] when it no longer matters",
    )
    budget: int | None = Field(
        None, ge=1, description="The amount the user gave, in PLN, for the whole trip"
    )
    budget_per_person: bool | None = Field(
        None, description="Send with every budget: true if it is for each person, false if for all"
    )
    style: str | None = Field(
        None, max_length=300, description="Wishes in a few words: beach, quiet, good food"
    )
    reject: list[Rejected] | None = Field(
        None, description="Destinations the user has just turned down. They will not come back"
    )
    forget: list[
        Literal["children_ages", "max_stops", "min_rating", "min_stars", "budget", "style"]
    ] = Field([], description="Fields to clear because the user no longer wants them")


class CoalaState(AgentState):
    """What LangGraph saves after every step of a conversation, next to the messages."""

    brief: NotRequired[dict[str, Any]]
    # Result of the last search: short numbers (F1, S1) pointing to offers in the database.
    found: NotRequired[dict[str, Any]]
    # Destinations with rough prices, by number (D1).
    ideas: NotRequired[dict[str, Any]]
    # Whole routes with rough prices, by number (R1).
    routes: NotRequired[dict[str, Any]]
    # Fixtures seen in this conversation, by number (M1).
    matches: NotRequired[dict[str, Any]]
    # Tours found so far, by number (T1), and the numbers of the day tours the user added.
    tours: NotRequired[dict[str, Any]]
    outings: NotRequired[list[str]]
    # The days of the plan as the model wrote them, also when they were not saved, and which choice
    # they are for. A correction or a change then sends only the days that differ.
    draft: NotRequired[dict[str, Any]]
    # Changes that make the trip cheaper, by number (C1), the note they are for and the places that
    # were already checked.
    savings: NotRequired[dict[str, Any]]
    # A variant is chosen, so what is left is the plan of the days.
    chosen: NotRequired[bool]


def brief_of(state: dict[str, Any]) -> TripBrief:
    return TripBrief.model_validate(state.get("brief") or {})


def searched_part(brief: TripBrief) -> dict[str, Any]:
    """The part of the note the offers depend on. A change here makes the old ones useless."""
    ignored = {"budget", "budget_per_person", "style", "rejected"}
    if brief.transport != "car":
        ignored.add("car")
    if brief.transport != "camper":
        ignored.add("camper")
    if brief.transport != "plane":
        ignored.add("hired_car")
    return brief.model_dump(exclude=ignored)


def main_place(brief: TripBrief) -> str | None:
    """The town they stay in the longest. The first stop may be only a night on the way."""
    return max(brief.route, key=lambda s: s.nights).city if brief.route else brief.destination


def places_of(brief: TripBrief) -> list[str | None]:
    return [stop.city for stop in brief.route] or [brief.destination]


def savings_hint(
    state: dict[str, Any], trips: list[list[str | None]], route: str | None = None
) -> str | None:
    """What the model should do when everything on the cards is over the budget. The check runs by
    itself once for a trip, because it takes time and many questions to the sources."""
    tried = (state.get("savings") or {}).get("tried") or []
    if any(places in tried for places in trips):
        return None
    how = f" with route {route}, or the number of a better one," if route else ""
    return (
        f"Everything is over the budget. Call find_savings{how} now, before you write to the user."
    )
