"""What the user wrote about a town, whatever the ending of its name."""

import re
from collections.abc import Sequence

from langchain_core.messages import AnyMessage, HumanMessage

from app.search.places import plain

# How the last letter of a name changes: w Pradze, w Madrycie, w Majorce.
SOFTER = {"g": "dz", "k": "c", "t": "c", "d": "dz", "r": "rz"}
# "powrót z Barcelony", "wracamy pociągiem z Barcelony", "z Barcelony do domu"
HOME = r"(?:powr[oa]\w*|wrac\w*|wroc\w*|do domu)"
# "zaczynamy w Wenecji", "potem Barcelona", "na koniec Rzym"
ORDER = r"(?:najpierw|zacz\w*|start\w*|poczat\w*|potem|nastepnie|pozniej|koniec|koncu|s?koncz\w*)"
# How far such a word may stand from the name, within one part of a sentence.
APART = r"\b[^.,;!?\n]{0,20}?\b"


def name_pattern(city: str) -> str:
    """Matches the name of a town in a plain text, in any form: "w Pradze" is Praga."""
    names = re.findall(r"\w+", plain(city.split(",")[0]))
    long = [form for name in names if len(name) > 3 for form in _forms(name)]
    # An ending has up to three letters, so "bardzo" is not Bari and "male" is not Malaga.
    name = "|".join([rf"(?:{'|'.join(long)})\w{{0,3}}"] if long else map(re.escape, names))
    return rf"\b(?:{name})\b"


def texts_of(messages: Sequence[AnyMessage]) -> list[str]:
    return [plain(m.content[-1]["text"]) for m in messages if isinstance(m, HumanMessage)]


def was_named(city: str, messages: list[AnyMessage]) -> bool:
    """Whether the user wrote the name of a town, in any form."""
    return any(re.search(name_pattern(city), text) for text in texts_of(messages))


def was_ordered(cities: list[str], messages: Sequence[AnyMessage]) -> bool:
    """Whether the user said where the route starts or ends, or what comes after what."""
    name = "|".join(name_pattern(city) for city in cities)
    said = "|".join(
        [
            rf"\b{HOME}{APART}ze? (?:{name})",
            rf"\bze? (?:{name}){APART}{HOME}\b",
            rf"\b{ORDER}{APART}(?:{name})",
        ]
    )
    return any(re.search(said, text) for text in texts_of(messages))


def _forms(name: str) -> set[str]:
    """What stays the same in all the cases of a Polish name, without the marks over letters."""
    stem = name[:-1] if name[-1] in "ay" or name.endswith("no") else name
    forms = {stem}
    if softer := SOFTER.get(stem[-1]):
        forms.add(stem[:-1] + softer)
    if name.endswith("en"):  # Wieden, do Wiednia
        forms.add(name[:-2] + "n")
    return forms
