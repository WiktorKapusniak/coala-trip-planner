"""Ready answers under a question, and changes of the trip note made on the screen."""

import pytest
from langchain_core.exceptions import ModelAPIError
from langchain_core.messages import AIMessage

from app.agent import guard
from app.agent.answers import Letters, neutral, split_answers
from tests.test_chat import CARDS, Script, talk  # noqa: F401

LIMITS = {"monthly_limit_per_user_usd": 100, "monthly_limit_usd": 100}


def test_answers_are_cut_out_and_checked():
    text = "Kiedy?\n<answers>W maju | W czerwcu|W maju | Obojętnie</answers>"
    assert split_answers(text) == ("Kiedy?", ["W maju", "W czerwcu", "Obojętnie"])
    assert split_answers("Kiedy?") == ("Kiedy?", [])
    assert split_answers("Ile? <answers>Do 3000 zł | Bez limitu</answers>") == ("Ile?", [])
    assert split_answers("Ile? <answers>a | b") == ("Ile?", ["a", "b"])
    # The model once forgot the tag.
    said = "Są trzy. Co zmienić? Tańsze noclegi | Inne loty"
    assert split_answers(said) == (
        "Są trzy. Co zmienić?",
        ["Tańsze noclegi", "Inne loty"],
    )
    assert split_answers("Kiedy?\nW maju | W czerwcu") == ("Kiedy?", ["W maju", "W czerwcu"])
    assert split_answers(f"Co? {'c' * 41} | b")[1] == []
    assert split_answers(f"Co? <answers>a | b | {'c' * 41}</answers>") == ("Co?", ["a", "b"])


def test_letters_never_show_a_part_of_the_tag():
    letters = Letters()
    pieces = ["Lepiej < 5 dni", " czy <ans", "wers>Tak | N", "ie</answers>"]
    assert [letters.add("1", p) for p in pieces] == ["Lepiej < 5 dn", "i czy ", "", ""]
    assert letters.add("2", "Nowa.") == "Nowa."


async def test_answers_stand_only_under_the_last_question(talk):  # noqa: F811
    model = Script(
        lines=[AIMessage("Kiedy?\n<answers>W maju | W lipcu</answers>"), AIMessage("Ok")]
    )
    chat = talk(model, **LIMITS)
    events = await chat.say("hej")
    view = events[-1]["view"]
    assert (view["answers"], view["entries"][-1]["text"]) == (["W maju", "W lipcu"], "Kiedy?")
    assert "answers" not in "".join(e["text"] for e in events)
    assert (await chat.say("W maju"))[0]["view"]["answers"] == []


async def change(chat, **edit):
    return await chat.client.patch(f"/api/conversations/{chat.id}/note", json=edit)


async def test_note_changes_without_the_model(talk):  # noqa: F811
    model = Script(lines=[*CARDS, CARDS[2], AIMessage("Szukam od nowa")])
    chat = talk(model, **LIMITS)
    await chat.say("hej")
    asked = len(model.seen)
    view = (await change(chat, budget=4000, budget_per_person=False)).json()
    assert (view["brief"]["budget"], view["search_needed"], view["can_retry"]) == (
        4000,
        False,
        False,
    )
    view = (await change(chat, origins=["Kraków", "Warszawa"], adults=3)).json()
    assert view["brief"]["origins"] == ["Kraków", "Warszawa"]
    assert view["search_needed"] is True
    assert len(view["entries"]) == 3 and len(model.seen) == asked
    await chat.say("Szukaj z nową notatką")
    assert '"adults":3' in model.seen[asked][-1].text
    assert "No current offers" in model.seen[-1][-1].text


async def test_wrong_changes_of_the_note_are_refused(talk):  # noqa: F811
    model = Script(lines=[*CARDS])
    chat = talk(model, **LIMITS)
    await chat.say("hej")
    crete = await change(chat, destination="Kreta")
    assert (crete.status_code, "duża wyspa" in crete.json()["detail"]) == (422, True)
    past = await change(chat, departure_date="2020-01-01", return_date="2020-01-05")
    assert "Sprawdź daty" in past.json()["detail"]
    for wrong in ({"adults": 0}, {"departure_date": "2027-05-08"}, {"tour": None}, {"rooms": 9}):
        assert (await change(chat, **wrong)).status_code == 422
    dates = {"departure_date": "2027-06-01", "return_date": "2027-06-05"}
    assert (await change(chat, **dates)).json()["brief"]["return_date"] == "2027-06-05"


async def test_note_filled_in_before_the_first_message(talk):  # noqa: F811
    model = Script(lines=[AIMessage("Dokąd?")])
    chat = talk(model, **LIMITS)
    chat.id = (await chat.client.post("/api/conversations")).json()["id"]
    view = (await change(chat, origins=["Gdańsk"])).json()
    assert (view["entries"], view["search_needed"]) == ([], False)
    view = (await chat.say("hej"))[-1]["view"]
    assert view["brief"]["origins"] == ["Gdańsk"]


async def test_broken_answer_comes_before_the_note(talk, monkeypatch):  # noqa: F811
    monkeypatch.setattr(guard, "WAITS", (0, 0, 0))
    chat = talk(Script(lines=[ModelAPIError("503")] * 4), **LIMITS)
    await chat.say("hej")
    answer = await change(chat, adults=3)
    assert "przerwana" in answer.json()["detail"]


def test_the_past_tense_does_not_guess_the_gender():
    assert neutral("Spalanie jest oszacowane, bo nie podałeś go.").endswith("nie podano go.")
    pairs = {
        "Wybrałaś": "Wybrano",
        "wspomniałeś": "wspomniano",
        "powiedziałeś": "powiedziano",
        "zmieniłaś": "zmieniono",
        "ustaliłeś": "ustalono",
        "odrzuciłeś": "odrzucono",
        "potwierdziłaś": "potwierdzono",
        "zaznaczyłeś": "zaznaczono",
        "poprosiłeś": "poproszono",
        "zrobiłaś": "zrobiono",
    }
    assert {word: neutral(word) for word in pairs} == pairs
    # Better the wrong gender than a word that does not exist.
    for word in ("byłeś", "chciałaś", "miałeś", "wziąłeś", "zostałeś", "jeździłeś"):
        assert neutral(word) == word
    # Coala speaks of itself in the masculine form.
    assert neutral("Wybrałem trasę i wybrałbym ją znowu") == "Wybrałem trasę i wybrałbym ją znowu"
    assert split_answers("Kiedy? Nie podałeś daty. <answers>W maju | W lipcu</answers>") == (
        "Kiedy? Nie podano daty.",
        ["W maju", "W lipcu"],
    )


@pytest.mark.parametrize("size", [1, 2, 3, 5, 100])
def test_letters_never_show_a_word_that_changes_later(size):
    said = "Zmieniłeś datę, a miasta nie podałeś. Kiedy? <answers>a | b</answers>"
    letters = Letters()
    pieces = [said[i : i + size] for i in range(0, len(said), size)]
    shown = "".join(letters.add("1", piece) for piece in pieces)
    assert shown.strip() == "Zmieniono datę, a miasta nie podano. Kiedy?"
