"""Turns a chosen trip into a PDF. Prices, dates and links come from the saved offers."""

from collections.abc import Sequence
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from weasyprint import HTML
from weasyprint.urls import URLFetcher, URLFetcherResponse

from app.agent.chat import Outings, PlanView, Variant
from app.agent.route_plan import MODES
from app.agent.state import TripBrief
from app.agent.tour_card import TourCard
from app.search.schemas import FlightOffer, Fuel, HireOffer, RideOffer, RoadOffer, Segment, Wait

HERE = Path(__file__).parent
WARSAW = ZoneInfo("Europe/Warsaw")
SYMBOLS = {"PLN": "zł", "EUR": "€", "USD": "$", "GBP": "£"}
FUELS: dict[Fuel, str] = {"petrol": "benzyna", "diesel": "diesel", "lpg": "LPG"}
WEEKDAYS = ["poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota", "niedziela"]
MONTHS = [
    "stycznia",
    "lutego",
    "marca",
    "kwietnia",
    "maja",
    "czerwca",
    "lipca",
    "sierpnia",
    "września",
    "października",
    "listopada",
    "grudnia",
]


class OwnFiles(URLFetcher):
    """The page may load only the files next to this one: no network and no other files."""

    def fetch(self, url: str, headers: dict[str, str] | None = None) -> URLFetcherResponse:
        path = Path.from_uri(url).resolve()  # ValueError for anything but file://
        if not path.is_relative_to(HERE):
            raise ValueError(f"{url} is outside {HERE}")
        return super().fetch(url, headers)


def render_trip(
    brief: TripBrief, variant: Variant, plan: PlanView | None, outings: Outings | None = None
) -> bytes:
    """Takes about a second of pure computing, so call it in a thread."""
    outings = outings or Outings()
    tours = [variant.tour] if variant.tour else []
    tours += outings.cards
    stays = [variant.stay, *([variant.after] if variant.after else []), *variant.more]
    offers = [variant.flight, variant.road, variant.hire, *stays, *variant.rides, *tours]
    html = pages.get_template("trip.html").render(
        place=brief.destination or variant.stay.name,
        route=route_title(variant),
        people=(brief.adults or 1) + len(brief.children_ages),
        variant=variant,
        flight=variant.flight,
        stays=stays,
        rides=variant.rides,
        road=variant.road,
        hire=variant.hire,
        hire_missing=brief.rents_car and not variant.hire,
        tours=tours,
        total=variant.total_price + outings.total_price,
        plan=plan,
        dates=travel_dates(variant),
        checked_at=min(offer.checked_at for offer in offers if offer),
    )
    return HTML(string=html, base_url=HERE.as_uri() + "/", url_fetcher=OwnFiles()).write_pdf(
        pdf_tags=True
    )


def route_title(variant: Variant) -> str | None:
    """ "Kopenhaga – Oslo – Bergen", only for a trip through several places."""
    if not variant.more:
        return None
    return " – ".join(town(stay.city) for stay in (variant.stay, *variant.more))


def town(city: str | None) -> str:
    return (city or "").split(",")[0]


def ride_name(ride: RideOffer) -> str:
    return f"{MODES[ride.mode]} {town(ride.start)} – {town(ride.end)}"


def burns(road: RoadOffer) -> str:
    """ "benzyna, 6,5 l na 100 km" """
    return f"{FUELS[road.fuel]}, {road.consumption:g}".replace(".", ",") + " l na 100 km"


def unknown_fees(road: RoadOffer) -> str:
    where = f": {', '.join(road.unchecked)}" if road.unchecked else ""
    return f"Części opłat drogowych lub promów nie dało się sprawdzić{where}"


def about_car(hire: HireOffer) -> str:
    """ "Fiat Panda lub podobne, skrzynia manualna, 5 miejsc, bez limitu kilometrów" """
    limit = f"limit {hire.km_limit} km" if hire.km_limit else "bez limitu kilometrów"
    parts = [
        f"{hire.name} lub podobne",
        "elektryczne" if hire.electric else "",
        "automat" if hire.automatic else "skrzynia manualna",
        plural(hire.seats, "miejsce", "miejsca", "miejsc"),
        limit if hire.km_known else "limit kilometrów sprawdź u sprzedawcy",
        f"kaucja {money(hire.deposit)} na karcie kredytowej" if hire.deposit else "",
    ]
    return ", ".join(filter(None, parts))


def ride_time(ride: RideOffer) -> str:
    if ride.departure is None or ride.arrival is None:
        return f"około {duration(ride.minutes)} od drzwi do drzwi, godzinę wybierasz u przewoźnika"
    later = f" ({day(ride.arrival)})" if ride.arrival.date() > ride.departure.date() else ""
    return f"{ride.departure:%H:%M} – {ride.arrival:%H:%M}{later}"


def travel_dates(variant: Variant) -> tuple[date, date]:
    """From the tickets, because flexible dates may differ from the ones in the trip note."""
    last_stay = [variant.stay, variant.after, *variant.more][-1 if variant.more else 1]
    flight, check_out = variant.flight, (last_stay or variant.stay).check_out
    if flight is None:
        return variant.stay.check_in, check_out
    last = flight.inbound[-1].arrival.date() if flight.inbound else check_out
    return flight.outbound[0].departure.date(), last


def money(amount: Decimal, currency: str = "PLN") -> str:
    """1234.5 -> "1 235 zł", rounded as on the cards."""
    whole = amount.quantize(Decimal(1), ROUND_HALF_UP)
    return f"{whole:,} {SYMBOLS.get(currency, currency)}".replace(",", " ").replace(" ", "\xa0")


def day(moment: date) -> str:
    return f"{moment.day}\xa0{MONTHS[moment.month - 1]}"


def weekday(moment: date) -> str:
    return WEEKDAYS[moment.weekday()]


def period(first: date, last: date) -> str:
    """ "8–15 maja 2027", "28 maja – 4 czerwca 2027" or both with years around New Year."""
    if first.year != last.year:
        return f"{day(first)} {first.year} – {day(last)} {last.year}"
    if first.month != last.month:
        return f"{day(first)} – {day(last)} {last.year}"
    return f"{first.day}–{day(last)} {last.year}" if first != last else f"{day(last)} {last.year}"


def plural(count: int, one: str, few: str, many: str) -> str:
    if count == 1:
        form = one
    elif count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14):
        form = few
    else:
        form = many
    return f"{count}\xa0{form}"


def duration(minutes: int) -> str:
    hours, rest = divmod(minutes, 60)
    parts = [f"{hours}\xa0h" if hours else "", f"{rest}\xa0min" if rest else ""]
    return " ".join(filter(None, parts))


def checked(moment: datetime) -> str:
    local = moment.astimezone(WARSAW)
    return f"{day(local)} {local.year}, {local:%H:%M}"


def length(tour: TourCard) -> str:
    if tour.days > 1:
        return plural(tour.days, "dzień", "dni", "dni")
    return duration(tour.minutes) if tour.minutes else ""


def stops(leg: Sequence[Segment]) -> str:
    count = len(leg) - 1
    return plural(count, "przesiadka", "przesiadki", "przesiadek") if count else "bez przesiadek"


def waiting(wait: Wait) -> str:
    change = (
        f"Czekanie w {wait.airport}"
        if wait.airport == wait.next_airport
        else f"Zmiana lotniska {wait.airport} na {wait.next_airport}"
    )
    return f"{change}, {duration(wait.minutes)}{', w nocy' if wait.overnight else ''}"


def bags(flight: FlightOffer) -> str:
    counted = [
        plural(flight.cabin_bags, "torba kabinowa", "torby kabinowe", "toreb kabinowych")
        if flight.cabin_bags
        else "",
        plural(flight.checked_bags, "bagaż", "bagaże", "bagaży") + " do luku"
        if flight.checked_bags
        else "",
    ]
    listed = ", ".join(filter(None, counted))
    return f"W cenie: {listed}" if listed else "Większy bagaż nie był doliczany do ceny"


def other_airport(flight: FlightOffer) -> str | None:
    """Somebody who leaves a car at the first airport has to know this."""
    start = flight.outbound[0].from_airport
    end = flight.inbound[-1].to_airport if flight.inbound else start
    return f"Wylot z {start}, a powrót na {end}" if start != end else None


def sentence(parts: Sequence[str]) -> str:
    """["Bez śniadania", "Oferta bezzwrotna"] -> "Bez śniadania, oferta bezzwrotna" """
    joined = ", ".join(part[:1].lower() + part[1:] for part in parts)
    return joined[:1].upper() + joined[1:]


def web(url: str | None) -> str | None:
    """Links come from other companies: only ordinary web addresses may be clicked."""
    return url if url and url.lower().startswith(("https://", "http://")) else None


def map_url(*parts: str | None) -> str:
    query = urlencode({"api": 1, "query": ", ".join(filter(None, parts))})
    return f"https://www.google.com/maps/search/?{query}"


# Hotel names and the plan are somebody else's text, so everything is escaped.
pages = Environment(loader=FileSystemLoader(HERE), autoescape=True, undefined=StrictUndefined)
pages.trim_blocks = pages.lstrip_blocks = True
pages.filters |= {
    "about_car": about_car,
    "bags": bags,
    "burns": burns,
    "checked": checked,
    "day": day,
    "duration": duration,
    # `length` is taken: Jinja counts items with it.
    "length_of": length,
    "money": money,
    "other_airport": other_airport,
    "ride_name": ride_name,
    "ride_time": ride_time,
    "sentence": sentence,
    "stops": stops,
    "town": town,
    "unknown_fees": unknown_fees,
    "waiting": waiting,
    "web": web,
    "weekday": weekday,
}
pages.globals |= {"map_url": map_url, "period": period, "plural": plural}
