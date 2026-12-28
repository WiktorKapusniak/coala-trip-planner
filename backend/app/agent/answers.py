"""Ready answers under the last question, so the user can press instead of writing.

The model writes them at the end of its text: <answers>Gdańsk | Warszawa</answers>. A tool for them
would mean one more question to the model, so two more seconds and more tokens every time.
"""

import re

OPEN = "<answers>"
WRITTEN = re.compile(r"<answers>(.*?)(?:</answers>|$)", re.DOTALL)
# The model sometimes forgets the tag: "Co zmienić? Tańsze noclegi | Inne loty".
UNTAGGED = re.compile(r"(?:(?<=[?.!:]\s)|(?<=\n)|^)([^?!\n|]+(?:\|[^?!\n|]+){1,3})\s*$")
MAX_ANSWERS = 4
MAX_LENGTH = 40
# Prices come only from the cards, also here. A budget is a number of the user, not a price, but
# the model does not know it, so it would be guessing.
MONEY = re.compile(r"\d\s*(zł|pln|eur|usd|€|\$)", re.IGNORECASE)


def split_answers(text: str) -> tuple[str, list[str]]:
    """The text for the user, and the answers worth a button: none, or two to four."""
    if found := WRITTEN.search(text):
        good = _worth_a_button(found[1])
        return WRITTEN.sub("", text).strip(), good if len(good) > 1 else []
    shown = visible(text).strip()
    if (found := UNTAGGED.search(shown)) and len(good := _worth_a_button(found[1])) > 1:
        return shown[: found.start()].strip(), good
    return shown, []


def _worth_a_button(written: str) -> list[str]:
    options = dict.fromkeys(" ".join(o.split()) for o in re.split(r"[|\n]", written))
    good = [o for o in options if 0 < len(o) <= MAX_LENGTH and not MONEY.search(o)]
    return good[:MAX_ANSWERS]


def visible(text: str) -> str:
    """The part of an unfinished text that can be shown already. The end may be a broken tag."""
    start = text.find(OPEN)
    if start >= 0:
        return text[:start]
    for size in range(min(len(OPEN) - 1, len(text)), 0, -1):
        if text.endswith(OPEN[:size]):
            return text[:-size]
    return text


class Letters:
    """Cuts the hidden part out of an answer that comes in pieces."""

    def __init__(self) -> None:
        self._id: str | None = None
        self._text = ""
        self._sent = 0

    def add(self, message_id: str | None, piece: str) -> str:
        """What can be sent to the screen after this piece."""
        if message_id != self._id:
            self._id, self._text, self._sent = message_id, "", 0
        self._text += piece
        ready = visible(self._text)
        new = ready[self._sent :]
        self._sent = max(self._sent, len(ready))
        return new
