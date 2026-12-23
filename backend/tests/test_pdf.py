"""The PDF of a trip. The first tests need no database, the last ones go through the API."""

import io
import json
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from pypdf import PdfReader

from app import db
from app.agent.chat import Outings, PlanView, Variant
from app.agent.stand_in import StandInModel
from app.agent.state import TripBrief
from app.agent.tour_card import TourCard
from app.api.chat import get_user_key
from app.main import app
from app.models import Trip
from app.pdf.render import HERE, OwnFiles, money, period, plural, render_trip
from app.search.airlines import airline_links
from app.search.schemas import FlightOffer, Segment, StayOffer, Ticket, TourOffer
from tests import test_chat
from tests.conftest import FIXTURES

talk = test_chat.talk
SENTENCE = test_chat.SENTENCE

CHECKED = datetime.fromisoformat("2026-12-23T19:30:00+00:00")
FIRST = date(2027, 5, 8)
BRIEF = TripBrief(
    origins=["Łódź"],
    destination="Catania, Włochy",
    departure_date=FIRST,
    return_date=FIRST + timedelta(days=7),
    adults=2,
    children_ages=[6],
)


def segment(number: str, start: str, end: str, departure: str, arrival: str) -> Segment:
    return Segment(
        carrier="Ryanair" if number.startswith("FR") else "Linie Przykładowe",
        flight_number=number,
        from_airport=start,
        to_airport=end,
        departure=datetime.fromisoformat(departure),
        arrival=datetime.fromisoformat(arrival),
    )


def trip(back_to: str = "WMI", **stay) -> Variant:
    """Made-up offers: two separate tickets, one with a night at the airport."""
    flight = FlightOffer(
        provider="kiwi",
        seller="Kiwi.com",
        total_price=Decimal("1874.40"),
        currency="PLN",
        url="https://example.com/loty",
        checked_at=CHECKED,
        outbound=[segment("FR1234", "WMI", "CTA", "2027-05-08T06:10", "2027-05-08T09:05")],
        inbound=[
            segment("XX210", "CTA", "BGY", "2027-05-15T21:40", "2027-05-15T23:35"),
            segment("XX877", "BGY", back_to, "2027-05-16T06:20", "2027-05-16T08:25"),
        ],
        tickets=[
            Ticket(route="WMI–CTA", total_price=Decimal(912), url="https://example.com/tam"),
            Ticket(route="CTA–WMI", total_price=Decimal("962.40"), url="https://example.com/wroc"),
        ],
        outbound_minutes=175,
        inbound_minutes=645,
        cabin_bags=2,
    )
    offer = {
        "provider": "trivago",
        "seller": "Booking.com",
        "total_price": Decimal(2630),
        "currency": "PLN",
        "url": "https://example.com/nocleg",
        "checked_at": CHECKED,
        "name": "Pensjonat Żółta Łódź",
        "check_in": FIRST,
        "check_out": FIRST + timedelta(days=7),
        "stars": 3,
        "rating": 8.7,
        "conditions": ["Bez śniadania", "Oferta bezzwrotna"],
        "location_hint": "0,6 km do: Centrum miasta",
    }
    return Variant(
        kind="sensible",
        why="",
        flight=flight,
        stay=StayOffer.model_validate(offer | stay),
        total_price=Decimal("4504.40"),
        currency="PLN",
        airline_links=airline_links(flight, 2, [6]),
    )


IDEAS = json.loads((FIXTURES / "plan_catania.json").read_text())


def plan(ideas=IDEAS) -> PlanView:
    def item(hour, what, place=None, note=None):
        url = place and f"https://example.com/mapa?q={place.replace(' ', '+')}"
        return {"hour": hour, "what": what, "note": note, "place": place, "map_url": url}

    days = [
        {
            "day": FIRST + timedelta(days=number),
            "title": title,
            "items": [item(*entry) for entry in entries],
        }
        for number, (title, entries) in enumerate(ideas)
    ]
    days[0]["items"].insert(0, item("09:05", "Lądowanie, lotnisko CTA"))
    note = "Bądź na lotnisku dwie godziny wcześniej"
    days[-1]["items"].append(item("21:40", "Odlot do domu, lotnisko CTA", note=note))
    return PlanView.model_validate({"days": days})


def read(pdf: bytes) -> tuple[PdfReader, str]:
    reader = PdfReader(io.BytesIO(pdf))
    return reader, " ".join(" ".join(p.extract_text() for p in reader.pages).split())


def links(reader: PdfReader) -> set[str]:
    notes = [note.get_object() for page in reader.pages for note in page.get("/Annots") or []]
    return {note["/A"]["/URI"] for note in notes if "/URI" in note.get("/A", {})}


def test_everything_from_the_offers_is_there():
    reader, text = read(render_trip(BRIEF, trip(), plan()))
    text = text.replace("\xa0", " ")
    for part in (
        "Włochy, 8–16 maja 2027, 3 osoby",
        "4 504 zł",
        "1 501 zł na osobę",
        "sprawdzone 23 grudnia 2026, 20:30",
        "Tam, sobota 8 maja",
        "Czekanie w BGY, 6 h 45 min, w nocy",
        "W cenie: 2 torby kabinowe",
        "Pensjonat Żółta Łódź",
        "8–15 maja 2027, 7 nocy",
        "Bez śniadania, oferta bezzwrotna",
        "bakłażan, pomidory i słona ricotta",
    ):
        assert part in text
    assert {
        "https://example.com/tam",
        "https://example.com/wroc",
        "https://example.com/nocleg",
        "https://example.com/mapa?q=Via+Etnea",
    } <= links(reader)
    assert any(url.startswith("https://www.ryanair.com/") for url in links(reader))


def test_tours_and_what_they_leave_out():
    first, second = FIRST + timedelta(days=1), FIRST + timedelta(days=3)
    etna = tour_card("T1", "Wejście na Etnę", 1, extra="Bilet na kolejkę, 50 EUR")
    islands = tour_card("T2", "Rejs po wyspach", 3, start=first)
    variant = trip(check_out=first)
    after = variant.stay.model_copy(update={"check_in": second, "name": "Drugi nocleg"})
    variant = variant.model_copy(update={"after": after, "tour": islands})
    outings = Outings(cards=[etna], total_price=etna.total_price)
    reader, text = read(render_trip(BRIEF, variant, plan(), outings))
    text = text.replace("\xa0", " ")
    for part in (
        "Nocleg przed wycieczką",
        "Nocleg po wycieczce",
        "5 404 zł",  # 4504.40 and the tour of one day
        "Bilet na kolejkę, 50 EUR",
        "od 9 maja, 3 dni",
        "Nie w cenie, słowami organizatora: Cable car 50 EUR",
    ):
        assert part in text
    assert {"https://example.com/T1", "https://example.com/T2"} <= links(reader)


def tour_card(number: str, name: str, days: int, **more) -> TourCard:
    offer = TourOffer(
        provider="viator",
        seller="Viator",
        total_price=Decimal(900),
        currency="PLN",
        url=f"https://example.com/{number}",
        checked_at=CHECKED,
        code=number,
        name="Etna Tour",
        people=3,
        price_per_person=Decimal(300),
        days=days,
        excluded=["Cable car 50 EUR"],
    )
    return TourCard.of(offer, number, name=name, why="x", **more)


def test_polish_letters_use_the_bundled_font():
    letters = "ąćęłńóśźż ĄĆĘŁŃÓŚŹŻ „” –"
    reader, text = read(render_trip(BRIEF, trip(name=letters), None))
    assert letters in text
    fonts = {
        font.get_object()["/BaseFont"].partition("+")[2]
        for page in reader.pages
        for font in page["/Resources"]["/Font"].values()
    }
    assert fonts
    assert all(font.startswith("Onest") for font in fonts)


def test_a_day_is_never_cut_between_pages():
    long = [(f"Tytuł{n}", [("10:00", "Długi opis " * 15, f"Koniec{n}")] * 5) for n in range(8)]
    reader, text = read(render_trip(BRIEF, trip(), plan(long)))
    pages = [page.extract_text() for page in reader.pages]
    assert len(pages) > 3
    for number in range(8):
        [page] = [p for p in pages if f"Tytuł{number}" in p]
        assert page.count(f"Koniec{number}") == 5
    assert f"{len(pages)} z {len(pages)}" in text


def test_text_from_others_cannot_load_files_or_run_links():
    evil = '<img src="file:///etc/passwd"><a href="https://evil.example">x</a>'
    stay = trip(name=evil, url="javascript:alert(1)")
    reader, text = read(render_trip(BRIEF, stay, None))
    assert "file:///etc/passwd" in text
    assert not [url for url in links(reader) if "evil" in url.partition("query=")[0]]
    assert not [url for url in links(reader) if url.startswith("javascript")]
    assert len(reader.pages[0].images) == 0


def test_only_own_files_are_loaded():
    own = OwnFiles()
    assert own.fetch((HERE / "trip.css").as_uri())
    for url in ("https://example.com/x.css", "file:///etc/passwd", f"{HERE.as_uri()}/../config.py"):
        with pytest.raises(ValueError):
            own.fetch(url)


def test_going_by_car_without_a_plan():
    own = trip()
    own = own.model_copy(update={"flight": None, "total_price": own.stay.total_price})
    reader, text = read(render_trip(BRIEF, own, None))
    assert len(reader.pages) == 1
    assert "8–15 maja 2027" in text
    assert "Loty" not in text
    assert "Planu dni jeszcze nie ma" in text


def test_everything_to_book_fits_on_the_first_page():
    for back_to in ("WMI", "WAW"):
        for days in (plan(), None):
            reader, _ = read(render_trip(BRIEF, trip(back_to), days))
            first = reader.pages[0].extract_text()
            assert "oferta bezzwrotna" in first
            assert ("Wylot z WMI, a powrót na WAW" in first) is (back_to == "WAW")
            assert len(reader.pages) == (3 if days else 1)


@pytest.mark.parametrize(
    "first, last, text",
    [
        (date(2027, 5, 8), date(2027, 5, 15), "8–15 maja 2027"),
        (date(2027, 5, 28), date(2027, 6, 4), "28 maja – 4 czerwca 2027"),
        (date(2027, 12, 28), date(2028, 1, 4), "28 grudnia 2027 – 4 stycznia 2028"),
        (date(2027, 5, 8), date(2027, 5, 8), "8 maja 2027"),
    ],
)
def test_period(first, last, text):
    assert period(first, last).replace("\xa0", " ") == text


def test_polish_numbers():
    nights = [plural(n, "noc", "noce", "nocy").replace("\xa0", " ") for n in (1, 2, 5, 12, 22)]
    assert nights == ["1 noc", "2 noce", "5 nocy", "12 nocy", "22 noce"]
    assert money(Decimal("1234567.5"), "EUR").replace("\xa0", " ") == "1 234 568 €"


async def test_download_after_the_choice(talk):
    chat = talk(StandInModel(), "stand-in")
    await chat.say(SENTENCE)
    url = f"/api/conversations/{chat.id}/pdf"
    assert (await chat.client.get(url)).status_code == 409

    view = (await chat.say("Wybieram wariant rozsądny", choice="sensible"))[-1]["view"]
    assert view["chosen"]["has_plan"] is False
    response = await chat.client.get(url)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["cache-control"] == "private, no-store"
    disposition = response.headers["content-disposition"]
    assert disposition == 'attachment; filename="coala-barcelona-2027-05-08.pdf"'
    _, text = read(response.content)
    assert "Hotel 1500" in text
    assert "2 100 zł" in text.replace("\xa0", " ")

    app.dependency_overrides[get_user_key] = lambda: "somebody else"
    assert (await chat.client.get(url)).status_code == 404
    missing = f"/api/conversations/{uuid.uuid4()}/pdf"
    assert (await chat.client.get(missing)).status_code == 404


async def test_the_plan_of_an_older_choice_is_left_out(talk):
    chat = talk(StandInModel(), "stand-in")
    await chat.say(SENTENCE)
    await chat.say("Wybieram wariant rozsądny", choice="sensible")
    async with db.SessionFactory() as session:
        saved = await session.get_one(Trip, uuid.UUID(chat.id))
        saved.plan = plan().model_dump(mode="json")
        await session.commit()
    url = f"/api/conversations/{chat.id}/pdf"
    assert "Taormina" in read((await chat.client.get(url)).content)[1]
    await chat.say("Wybieram wariant najtańszy", choice="cheapest")
    _, text = read((await chat.client.get(url)).content)
    assert "Taormina" not in text
    assert "Hotel 1000" in text
