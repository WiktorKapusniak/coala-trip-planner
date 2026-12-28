"""What the user said about the towns of a route."""

import pytest
from langchain_core.messages import HumanMessage

from app.agent.spoken import was_ordered

CITIES = ["Wenecja, Włochy", "Barcelona, Hiszpania", "Praga, Czechy"]


@pytest.mark.parametrize(
    ("text", "ordered"),
    [
        ("Z Warszawy do Wenecji, a powrót z Barcelony. We wrześniu, 9 dni", True),
        ("Chcę wrócić samolotem z Barcelony", True),
        ("lot powrotny z Barcelony", True),
        ("a potem z Pragi do domu", True),
        ("Zaczynamy w Wenecji", True),
        ("najpierw Praga, potem Wenecja", True),
        ("Wenecja i Barcelona we wrześniu, 9 dni", False),
        ("Wenecja, Praga i powrót do Warszawy", False),
        ("Wracamy 9 maja. Z Pragi chcemy zobaczyć tylko most", False),
        ("Barcelona, koncert i plaża", False),
    ],
)
def test_said_order_is_noticed(text, ordered):
    message = HumanMessage([{"type": "text", "text": text}])
    assert was_ordered(CITIES, [message]) is ordered
