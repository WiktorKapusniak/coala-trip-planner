"""What the app remembers about a person between conversations."""

from langchain_core.messages import AIMessage, ToolMessage

from tests.test_agent_parts import FLIGHTS, STAYS
from tests.test_chat import CARDS, NOTE, Script, call, talk  # noqa: F401
from tests.test_ideas import Explorer

LIMITS = {"monthly_limit_per_user_usd": 100, "monthly_limit_usd": 100}


async def profile_of(chat) -> dict:
    return (await chat.client.get("/api/profile")).json()


async def test_new_trip_starts_from_the_last_one(talk):  # noqa: F811
    reject = {"reject": [{"place": "Katania", "why": "za gorąco"}]}
    look = {"when": {"first_day": "2027-05-08", "last_day": "2027-05-15"}, "nights": 7}
    model = Script(
        lines=[
            call("update_trip_brief", changes=NOTE | reject | {"checked_bags": 1}),
            *CARDS[1:],
            AIMessage("Dokąd?"),
            call("check_destinations", treat=None, areas=[{"name": "Sicily"}], **look),
            AIMessage("Może Palermo?"),
        ]
    )
    chat = talk(model, **LIMITS)
    chat.service._engine = Explorer(FLIGHTS, STAYS)
    view = (await chat.say("hej"))[-1]["view"]
    assert "usual" not in model.seen[0][-1].text
    chat.id = ""
    view = (await chat.say("coś nowego"))[-1]["view"]
    context = model.seen[4][-1].text
    assert 'usual for this person: "origins":["Warszawa"],"adults":2,"checked_bags":1' in context
    assert "turned down on earlier trips: Katania (za gorąco)" in context
    brief = view["brief"]
    assert (brief["origins"], brief["adults"], brief["checked_bags"]) == (["Warszawa"], 2, 1)
    assert (brief["destination"], brief["rejected"]) == (None, [])
    (await chat.say("gdzieś, gdzie ciepło"))
    assert "usual" not in model.seen[-1][-2].text
    prices = next(m.text for m in reversed(model.seen[-1]) if isinstance(m, ToolMessage))
    assert "TURNED DOWN ON AN EARLIER TRIP: za gorąco" in prices.splitlines()[1]
    assert "TURNED DOWN" not in prices.splitlines()[2]


async def test_person_corrects_the_profile(talk):  # noqa: F811
    model = Script(
        lines=[
            call("remember", words="zawsze z Krakowa", usual={"origins": ["Kraków"]}),
            call("remember", words="Zawsze latam z Gdańska", usual={"origins": ["Gdańsk"]}),
            call("update_trip_brief", changes={"reject": [{"place": "Oslo", "why": "drogo"}]}),
            call("update_trip_brief", changes=NOTE | {"destination": "Oslo"}),
            AIMessage("ok"),
        ]
    )
    chat = talk(model, **LIMITS)
    empty = await profile_of(chat)
    assert (empty["guessed"], empty["usual"]["origins"], empty["rejected"]) == (True, [], [])
    await chat.say("zawsze latam z Gdańska")
    refused, saved, *_ = [m.text for m in model.seen[-1] if isinstance(m, ToolMessage)]
    assert "did not write that" in refused and "Saved for the next trips" in saved
    known = await profile_of(chat)
    # They wanted Oslo after all, and a trip from Warsaw does not change what is usual.
    assert (known["guessed"], known["usual"]["origins"]) == (False, ["Gdańsk"])
    assert known["rejected"] == []

    new = {"usual": {"origins": ["Gdynia"], "adults": 3}, "rejected": [{"place": "Rzym"}] * 2}
    known = (await chat.client.put("/api/profile", json=new)).json()
    assert (known["usual"]["adults"], len(known["rejected"])) == (3, 1)
    known = (await chat.client.put("/api/profile", json={})).json()
    assert (known["guessed"], known["rejected"]) == (True, [])
    bad = await chat.client.put("/api/profile", json={"usual": {"adults": 0}})
    assert bad.status_code == 422
