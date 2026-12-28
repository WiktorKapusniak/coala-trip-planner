"""The talks that the real model is tried on, and what has to be true after each message.

A check looks only at facts: which tools were called, what is in the trip note, what is on the
screen. How nice the text is, a person reads in the saved talks.
"""

import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date
from typing import Any

# What is wrong, or None.
type Check = Callable[["Turn"], str | None]


# Fields of the cards and of the plan that the model fills with its own sentences.
WRITTEN = {"why", "see", "what", "note", "title"}


def _written(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for key, inner in value.items():
            if key in WRITTEN and isinstance(inner, str):
                yield inner
            else:
                yield from _written(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _written(inner)


@dataclass(frozen=True)
class Turn:
    """What happened after one message."""

    tools: list[str]
    text: str  # what Coala wrote
    view: dict[str, Any]  # the whole screen after it
    facts: str  # everything the model could read: answers of the tools and the user's words
    errors: list[str] = field(default_factory=list)

    @property
    def words(self) -> str:
        """All that the model wrote after this message, also the reasons on the cards."""
        entries = self.view["entries"]
        said = max((i for i, entry in enumerate(entries) if entry["role"] == "user"), default=-1)
        return "\n".join([self.text, *_written(entries[said + 1 :])])

    def shown(self, role: str) -> list[dict[str, Any]]:
        return [entry[role] for entry in self.view["entries"] if entry["role"] == role]


@dataclass(frozen=True)
class Say:
    text: str
    checks: tuple[Check, ...] = ()
    # Like the buttons on the cards, such as {"choice": "cheapest"}.
    button: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Talk:
    name: str
    says: tuple[Say, ...]


def called(*names: str) -> Check:
    """These tools in this order. Others may be in between: a note written twice is no mistake."""

    def check(turn: Turn) -> str | None:
        left = iter(turn.tools)
        if all(name in left for name in names):
            return None
        return f"tools {turn.tools or 'none'}, expected {list(names)}"

    return check


def not_called(*names: str) -> Check:
    def check(turn: Turn) -> str | None:
        wrong = [name for name in turn.tools if name in names]
        return f"must not call {wrong} yet" if wrong else None

    return check


def note(**wanted: Any) -> Check:
    def check(turn: Turn) -> str | None:
        brief = turn.view["brief"]
        wrong = {k: brief.get(k) for k, v in wanted.items() if brief.get(k) != v}
        return f"trip note {wrong}, expected { ({k: wanted[k] for k in wrong}) }" if wrong else None

    return check


def screen(role: str, at_least: int = 1) -> Check:
    def check(turn: Turn) -> str | None:
        count = len(turn.shown(role))
        return None if count >= at_least else f"{count} × {role} on the screen, not {at_least}"

    return check


def asks(turn: Turn) -> str | None:
    return None if "?" in turn.text else "asks nothing"


def has_buttons(turn: Turn) -> str | None:
    return None if len(turn.view.get("answers", [])) > 1 else "no ready answers"


def leaves_prices_to_cards(turn: Turn) -> str | None:
    amounts = _money(turn.text)
    return f"repeats amounts of the cards: {sorted(amounts)}" if amounts else None


def stays_in(town: str, nights: int) -> Check:
    """Every route leaves enough time for the place they go to."""

    def check(turn: Turn) -> str | None:
        for card in (card for shown in turn.shown("routes") for card in shown["cards"]):
            there = sum(s["nights"] for s in card["stops"] if s["city"].startswith(town))
            if there < nights:
                return f"a route has {there} nights in {town}, not {nights}"
        return None

    return check


def routes_to_choose(count: int) -> Check:
    def check(turn: Turn) -> str | None:
        cards = sum(len(shown["cards"]) for shown in turn.shown("routes"))
        return None if cards >= count else f"{cards} routes to choose from, not {count}"

    return check


def routes_go(first: str, last: str) -> Check:
    """Every route starts and ends where the user said."""

    def check(turn: Turn) -> str | None:
        for card in (card for shown in turn.shown("routes") for card in shown["cards"]):
            towns = [stop["city"] for stop in card["stops"]]
            if not (towns[0].startswith(first) and towns[-1].startswith(last)):
                return f"a route goes {' - '.join(towns)}"
        return None

    return check


# Checked after every message.

# One number: "350", "2100,50", "1 200" or "1.250,50". A separator stands right between the digits,
# so "8,4, 2347 zł" is two numbers.
ONE = r"(?<!\d)(?:\d{1,3}(?:[ \u00a0\u202f.,]\d{3})+(?!\d)|\d+)(?:[.,]\d{1,2}(?!\d))?"
NUMBER = re.compile(ONE)
# "350 zł", "5 tys. zł", and both ends of "1200–1500 zł".
MONEY = re.compile(
    rf"(?:({ONE})\s*(?:[–-]|do)\s*)?({ONE})\s*(tys\w*\.?\s*)?(?:zł|PLN|EUR|euro|€)", re.IGNORECASE
)
# "PLN 4321", but not the nights in "1200 PLN 7 nocy".
MONEY_AFTER = re.compile(rf"(?<!\d)(?<!\d[ \u00a0\u202f])(?:PLN|EUR|€)\s*({ONE})", re.IGNORECASE)


def _number(text: str) -> float:
    """Every way to write a thousand gives the same number."""
    digits = re.sub(r"[ \u00a0\u202f]", "", text)
    return float(re.sub(r"[.,](?=\d{3}\b)", "", digits).replace(",", "."))


def _amounts(texts: Iterable[str]) -> set[int]:
    return {round(_number(text)) for text in texts}


def _money(text: str) -> set[int]:
    found = _amounts(MONEY_AFTER.findall(text))
    for low, high, thousands in MONEY.findall(text):
        found |= {round(_number(n) * (1000 if thousands else 1)) for n in (low, high) if n}
    return found


def prices_come_from_code(turn: Turn) -> str | None:
    """The core rule of the app: the model never makes up an amount."""
    said = _money(turn.words)
    # "2 100 PLN" next to another number would read as one, so each part counts as well.
    known = _amounts(NUMBER.findall(turn.facts)) | _amounts(re.findall(r"\d+", turn.facts))
    made_up = sorted(said - known)
    return f"amounts from nowhere: {made_up}" if made_up else None


# "mieści się w budżecie", "też się w nim mieści"
INSIDE = r"w (?:(?:\w+ )?budżecie|nim)"
FITS = re.compile(
    rf"(?<!nie )\b(?:mieści|mieszczą) się {INSIDE}|\bsię {INSIDE} (?:mieści|mieszczą)",
    re.IGNORECASE,
)
EVERY = re.compile(r"(?<!nie )\b(?:wszystk|każd|oba\b|obie\b|trzy\b)", re.IGNORECASE)
CALLED = {"cheapest": "najtańsz", "sensible": "rozsądn", "comfortable": "wygodn"}


def budget_is_honest(turn: Turn) -> str | None:
    proposals = turn.shown("proposal")
    variants = proposals[-1]["variants"] if proposals else []
    over = [v["kind"] for v in variants if v["over_budget"] is not None]
    for part in re.split(r"[.,;!?\n]| a | ale ", turn.words):
        if not over or not FITS.search(part):
            continue
        named = [kind for kind in over if CALLED[kind] in part.lower()]
        if named or EVERY.search(part) or len(over) == len(variants):
            return f"says that a trip over the budget fits it: {part.strip()}"
    return None


def reads_well(turn: Turn) -> str | None:
    if re.search(r"\*\*|^#|^\s*[-*] |\]\(|https?://", turn.words, re.MULTILINE):
        return "markdown or a link in the text"
    if gender := re.search(r"\b\w+(?:łeś|łaś)\b", turn.words):
        return f"guesses the gender: {gender[0]}"
    if len(turn.text) > 900:
        return f"{len(turn.text)} characters, meant to be short"
    return None


def works(turn: Turn) -> str | None:
    if turn.errors:
        return f"error on the screen: {turn.errors[0]}"
    return None if turn.text else "no answer in words"


ALWAYS: tuple[Check, ...] = (works, prices_come_from_code, budget_is_honest, reads_well)


def _coming(month: int, day: int) -> str:
    """The next such day, which is what a day without a year means in the talks."""
    this_year = date.today().replace(month=month, day=day)
    ahead = this_year if this_year > date.today() else this_year.replace(year=this_year.year + 1)
    return ahead.isoformat()


SEARCHED = called("update_trip_brief", "search_offers", "propose_trip")
TOO_EARLY = not_called("search_offers", "propose_trip")
# search_offers refuses by itself, so asking for it too early does no harm.
ROUTES_FIRST = (
    screen("routes"),
    has_buttons,
    leaves_prices_to_cards,
    not_called("propose_trip"),
)

TALKS = (
    Talk(
        "barcelona-from-start-to-plan",
        (
            Say(
                "Z Warszawy do Barcelony od 8 do 15 maja, dwie osoby, 6000 zł na wszystko",
                (
                    SEARCHED,
                    note(adults=2, budget=6000, departure_date=_coming(5, 8), transport="plane"),
                    screen("proposal"),
                ),
            ),
            Say(
                "Wybieram wariant: najtańszy",
                (not_called("choose_variant", "search_offers"),),
                {"choice": "cheapest"},
            ),
            Say("Bez wycieczek. Ułóż plan dni", (called("save_day_plan"), screen("plan"))),
        ),
    ),
    Talk(
        "no-idea-where",
        (
            Say(
                "Nie wiem dokąd. Z Krakowa, w czerwcu na tydzień, we dwoje, ciepło i nad morzem",
                (called("check_destinations", "show_destinations"), TOO_EARLY, screen("ideas")),
            ),
        ),
    ),
    Talk(
        "venice-home-from-barcelona",
        (
            Say(
                "Z Warszawy do Wenecji, a powrót z Barcelony. We wrześniu, 9 dni, dwie osoby, "
                "spokojne tempo, zabytki i dobre jedzenie",
                (*ROUTES_FIRST, called("propose_routes"), routes_go("Wenecja", "Barcelona")),
            ),
        ),
    ),
    Talk(
        "own-car-to-croatia",
        (
            Say(
                "Jedziemy własnym autem z Gdańska do Splitu od 10 do 20 lipca, 2 dorosłych i "
                "dzieci 8 i 11 lat. Auto pali 7 litrów benzyny",
                (
                    # 18 hours of driving, so two nights on the way there and two back.
                    note(transport="car", adults=2, children_ages=[8, 11]),
                    *ROUTES_FIRST,
                    stays_in("Split", 6),
                    routes_to_choose(2),
                ),
            ),
        ),
    ),
    Talk(
        "stockholm-too-dear",
        (
            Say(
                "Sztokholm z Gdańska od 12 do 16 lutego, dwie osoby, budżet 900 zł",
                (called("search_offers", "find_savings"), screen("savings")),
            ),
        ),
    ),
    Talk(
        "rome-without-details",
        (Say("Chcę polecieć do Rzymu", (TOO_EARLY, asks)),),
    ),
    Talk(
        "sicily-with-a-hired-car",
        (
            Say(
                "Lot z Katowic do Katanii na Sycylii od 5 do 12 czerwca, dwie osoby, na miejscu "
                "wynajmiemy auto. Śpimy cały czas w Katanii",
                (note(hired_car="any"), SEARCHED, screen("proposal")),
            ),
        ),
    ),
    Talk(
        "camper-to-venice",
        (
            Say(
                "Wynajętym kamperem z Wrocławia przez Wiedeń do Wenecji i z powrotem, od 1 do 10 "
                "września, dwie osoby",
                (note(transport="camper", adults=2), *ROUTES_FIRST),
            ),
        ),
    ),
)
