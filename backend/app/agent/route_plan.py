"""The plan of the days on a route: which town a day belongs to, and the rides between them. The
hours and the way to travel come from the offers, not from the model."""

from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from app.agent.finder import Pair
from app.search.schemas import RideMode, RideOffer, RoadLeg

if TYPE_CHECKING:
    from app.agent.plan_tools import PlanDay

MODES: dict[RideMode, str] = {
    "plane": "Lot",
    "train": "Pociąg",
    "bus": "Autobus",
    "ferry": "Prom",
    "car": "Samochodem",
}
CAMPER = "Kamperem"
# To the station and with a little to spare. A flight counts the airports already.
BEFORE = timedelta(minutes=30)
AIRPORT = timedelta(hours=2)


def rides_of(chosen: Pair) -> dict[str, RideOffer]:
    """By the numbers the model uses in the plan, in the order of travelling."""
    return {f"X{number}": ride for number, ride in enumerate(chosen.rides, 1)}


def stops_for_model(chosen: Pair) -> list[str]:
    lines = []
    for number, stay in enumerate(chosen.stays):
        lines.append(
            f"{stay.city}, {stay.check_in} to {stay.check_out}: {stay.name}, "
            f"{stay.location_hint or 'no address'}"
        )
        if number < len(chosen.rides):
            ride = chosen.rides[number]
            hours = f"{ride.minutes // 60}h{ride.minutes % 60:02}"
            when = "the hour is not known, plan about when to leave"
            if ride.departure and ride.arrival:
                when = f"{ride.departure:%Y-%m-%d %H:%M} to {ride.arrival:%Y-%m-%d %H:%M}"
            lines.append(f"X{number + 1} on {ride.day}: {ride.mode} to {ride.end}, {hours}, {when}")
    lines.append(
        "In the plan put every ride once, on its day, as an item with its number in ride. Plan the "
        "town they leave before it and the next one after it. Give each day only what is in the "
        "town of that day or a short trip away."
    )
    return lines


def town_on(chosen: Pair, day: date) -> str:
    """Where they wake up. On the day of a move it is still the town they leave, and after a night
    on board the one they come to."""
    slept = [s for s in chosen.stays if s.check_in < day <= s.check_out]
    reached = [s for s in chosen.stays if s.check_in <= day]
    return (slept or reached[-1:] or chosen.stays)[0].city or ""


def with_towns(days: "list[PlanDay]", chosen: Pair) -> "list[PlanDay]":
    """Every item gets its town, for the map and the opening hours, and rides their hours.

    Raises ValueError when a ride is missing or something else is planned during it.
    """
    if not chosen.more:
        return days
    rides = rides_of(chosen)
    told = [(item.ride, day.day) for day in days for item in day.items if item.ride]
    if unknown := [number for number, _ in told if number not in rides]:
        raise ValueError(f"There is no ride {', '.join(unknown)}. They are {', '.join(rides)}")
    if told != [(number, ride.day) for number, ride in rides.items()]:
        wanted = "; ".join(f"{n} to {r.end} on {r.day}" for n, r in rides.items())
        raise ValueError(f"Put every ride in the plan exactly once, on its day: {wanted}")
    result = []
    for day in days:
        town, busy = town_on(chosen, day.day), _busy(chosen, day.day)
        items = []
        for item in day.items:
            if item.ride:
                ride = rides[item.ride]
                town = ride.end
                hour = f"{ride.departure:%H:%M}" if ride.departure else item.hour
                items.append(item.model_copy(update={"hour": hour, "can_close": False}))
                continue
            moment = datetime.combine(day.day, datetime.strptime(item.hour, "%H:%M").time())
            for start, end, ride in busy:
                if start < moment < end:
                    raise ValueError(
                        f"'{item.what}' at {day.day} {item.hour} is during the {ride.mode} to "
                        f"{ride.end}, with the way to it from {start:%H:%M} to {end:%m-%d %H:%M}"
                    )
            items.append(item.model_copy(update={"town": item.town or town}))
        items.sort(key=lambda i: i.hour)
        result.append(day.model_copy(update={"items": items}))
    return result


def _busy(chosen: Pair, day: date) -> list[tuple[datetime, datetime, RideOffer]]:
    """The rides with known hours that touch this day, with the time to get to them."""
    return [
        (r.departure - (AIRPORT if r.mode == "plane" else BEFORE), r.arrival, r)
        for r in chosen.rides
        if r.departure and r.arrival and r.departure.date() <= day <= r.arrival.date()
    ]


def ride_item(ride: RideOffer, hour: str, camper: bool = False) -> dict[str, Any]:
    """The line of the plan about a move."""
    by = CAMPER if camper and ride.mode == "car" else MODES[ride.mode]
    start, end = (city.split(",")[0] for city in (ride.start, ride.end))
    about = [ride.seller, f"około {duration(ride.minutes)} od drzwi do drzwi"]
    if ride.arrival:
        morning = " następnego dnia" if ride.nights else ""
        about = [ride.seller, f"na miejscu o {ride.arrival:%H:%M}{morning}"]
    elif ride.road_km:
        about = [_drive(ride.road_km, ride.minutes)]
    else:
        about.append("godzinę sprawdź u przewoźnika")
    if ride.from_place:
        about.insert(1, f"z: {ride.from_place}")
    return {
        "hour": hour,
        "what": f"{by}: {start} – {end}",
        "note": ", ".join(filter(None, about)),
        "place": None,
        "map_url": None,
        "ride": ride.mode,
    }


def road_note(leg: RoadLeg) -> str:
    return _drive(leg.km, leg.minutes)


def _drive(km: int, minutes: int) -> str:
    return f"{km} km, około {duration(minutes)} jazdy bez postojów"


def add_towns(plan: dict[str, Any], chosen: Pair) -> None:
    """The town of each day, for its photo and the heading."""
    if not chosen.more:
        return
    arrivals = {ride.day + timedelta(days=ride.nights): ride for ride in chosen.rides}
    for day in plan["days"]:
        moment = date.fromisoformat(day["day"])
        here = town_on(chosen, moment)
        day["town"] = arrivals[moment].end if moment in arrivals else here


def duration(minutes: int) -> str:
    parts = (f"{minutes // 60} h" if minutes >= 60 else "", f"{minutes % 60} min")
    return " ".join(p for p in parts if p and p != "0 min")
