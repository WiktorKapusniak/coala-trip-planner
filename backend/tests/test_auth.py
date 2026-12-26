"""Tokens signed here with our own key, so every way of cheating can be tried without Supabase."""

import json
import re
import time
import uuid

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI, Response
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import ValidationError
from sqlalchemy import select

from app import db
from app.agent.chat import ChatService
from app.agent.graph import build_agent
from app.agent.stand_in import StandInModel
from app.api.chat import get_chat
from app.auth import LocalLogin, SupabaseLogin, build_login, get_login
from app.config import Settings
from app.main import allow_website, app
from app.models import ModelCall
from tests.test_agent_parts import FLIGHTS, STAYS, FakeEngine
from tests.test_chat import FakeFixtures

PROJECT = "https://project.supabase.co"
PUBLIC_KEY = "sb_publishable_test"
ANNA, OLEK = "anna@example.com", "olek@example.com"
KEY, STRANGE_KEY = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
OPEN = {("GET", "/health"), ("GET", "/api/login")}
SENTENCE = "Warszawa - Barcelona, 2027-05-08 do 2027-05-15, 2 osoby, 2000 zł"


def public_keys() -> dict:
    key = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(KEY.public_key()))
    return {"keys": [key | {"kid": "one", "alg": "ES256", "use": "sig"}]}


def token(email: str = ANNA, key=KEY, algorithm: str = "ES256", kid: str = "one", **claims) -> str:
    """The same claims as in a real Supabase token. None removes a claim."""
    values = {
        "iss": f"{PROJECT}/auth/v1",
        "aud": "authenticated",
        "role": "authenticated",
        "sub": str(uuid.uuid5(uuid.NAMESPACE_DNS, email)),
        "email": email,
        "exp": int(time.time()) + 3600,
        "amr": [{"method": "oauth", "timestamp": int(time.time())}],
        **claims,
    }
    values = {name: value for name, value in values.items() if value is not None}
    return jwt.encode(values, key, algorithm=algorithm, headers={"kid": kid})


def forged_with_public_key() -> str:
    """The classic trick: the public key, known to all, used as the password of HS256."""
    pem = KEY.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    head, body, _ = token(key="x" * 32, algorithm="HS256").split(".")
    signer = jwt.algorithms.HMACAlgorithm(jwt.algorithms.HMACAlgorithm.SHA256)
    signature = signer.sign(f"{head}.{body}".encode(), pem)
    return f"{head}.{body}.{jwt.utils.base64url_encode(signature).decode()}"


def changed_after_signing() -> str:
    head, _, signature = token("stranger@example.com").split(".")
    return ".".join([head, token(ANNA).split(".")[1], signature])


def bearer(value: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {value}"}


@pytest.fixture
async def client(monkeypatch):
    keys = jwt.PyJWKClient(f"{PROJECT}/auth/v1/.well-known/jwks.json")

    def fetch():
        keys.jwk_set_cache.put(public_keys())
        return public_keys()

    monkeypatch.setattr(keys, "fetch_data", fetch)
    login = SupabaseLogin(PROJECT, frozenset({ANNA, OLEK}), keys)
    app.dependency_overrides[get_login] = lambda: login
    app.state.model_name = "stand-in"
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://coala.example") as client:
        client.keys = keys
        yield client
    app.dependency_overrides.clear()
    await db.engine.dispose()


@pytest.fixture
def chats(client, database):
    """The same client, with a working agent and database behind it."""
    agent = build_agent(StandInModel(), "stand-in", Settings(_env_file=None), InMemorySaver())
    engine = FakeEngine(FLIGHTS, STAYS)
    service = ChatService(agent, engine, FakeFixtures(), db.SessionFactory)
    app.dependency_overrides[get_chat] = lambda: service
    return client


async def test_every_address_needs_login(client):
    """Also the ones added later: a new address without login fails here."""
    addresses = [
        (method.upper(), path)
        for path, methods in app.openapi()["paths"].items()
        for method in methods
    ]
    closed = set(addresses) - OPEN
    assert len(closed) >= 8
    for method, path in closed:
        url = re.sub(r"{\w+}", str(uuid.uuid4()), path)
        response = await client.request(method, url, json={"text": "hej"})
        assert response.status_code == 401, f"{method} {path} is open"


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "not a token",
        token(key=STRANGE_KEY),
        token(key=STRANGE_KEY, kid="unknown"),
        token(exp=int(time.time()) - 60),
        token(exp=None),
        token(sub=None),
        token(iss="https://another.supabase.co/auth/v1"),
        token(aud="anon"),
        token(role="anon"),
        jwt.encode(
            {"sub": "x", "email": ANNA, "aud": "authenticated"},
            None,
            algorithm="none",
            headers={"kid": "one"},
        ),
        forged_with_public_key(),
        changed_after_signing(),
    ],
    ids=[
        "empty",
        "garbage",
        "strange key",
        "unknown key id",
        "expired",
        "never expires",
        "no person",
        "another project",
        "wrong audience",
        "wrong role",
        "unsigned",
        "forged with the public key",
        "changed after signing",
    ],
)
async def test_bad_tokens(client, bad):
    assert (await client.get("/api/me", headers=bearer(bad))).status_code == 401


@pytest.mark.parametrize(
    "stranger",
    [
        token("stranger@example.com"),
        token(email=""),
        token(amr=[{"method": "password", "timestamp": 1}]),
        token(amr=None),
    ],
    ids=["not on the list", "no address", "password instead of Google", "unknown way"],
)
async def test_not_invited(client, stranger):
    for path in ("/api/me", "/api/conversations", "/api/ai", "/api/profile"):
        assert (await client.get(path, headers=bearer(stranger))).status_code == 403
    response = await client.post("/api/conversations", headers=bearer(stranger))
    assert response.status_code == 403


async def test_invited_person_gets_in(client):
    response = await client.get("/api/me", headers=bearer(token("Anna@Example.com")))
    assert response.json() == {"email": ANNA}


async def test_no_public_keys_means_no_entry(client, monkeypatch):
    def broken():
        raise jwt.PyJWKClientConnectionError("no network")

    monkeypatch.setattr(client.keys, "fetch_data", broken)
    assert (await client.get("/api/me", headers=bearer(token()))).status_code == 503


async def test_each_person_sees_only_their_own_trips(chats):
    anna_id = str(uuid.uuid4())
    anna, olek = bearer(token(sub=anna_id)), bearer(token(OLEK, sub=str(uuid.uuid4())))
    trip = (await chats.post("/api/conversations", headers=anna)).json()["id"]
    url = f"/api/conversations/{trip}"
    await chats.post(f"{url}/messages", headers=anna, json={"text": SENTENCE})

    assert (await chats.get(url, headers=olek)).status_code == 404
    sent = await chats.post(f"{url}/messages", headers=olek, json={"text": "hej"})
    assert sent.status_code == 404
    assert (await chats.post(f"{url}/retry", headers=olek)).status_code == 404
    assert (await chats.get("/api/conversations", headers=olek)).json() == []
    assert (await chats.get("/api/profile", headers=olek)).json()["usual"]["origins"] == []

    assert (await chats.get(url, headers=anna)).status_code == 200
    [summary] = (await chats.get("/api/conversations", headers=anna)).json()
    assert summary["id"] == trip
    assert summary["title"] == SENTENCE
    assert summary["destination"] == "Barcelona"
    assert summary["departure_date"] == "2027-05-08"
    assert summary["chosen"] is False

    # The monthly limit for one person adds up these rows.
    async with db.SessionFactory() as session:
        calls = select(ModelCall.user_key).where(ModelCall.conversation_id == uuid.UUID(trip))
        assert set(await session.scalars(calls)) == {anna_id}


async def test_last_used_trip_is_first_and_keeps_its_title(chats):
    me = bearer(token(sub=str(uuid.uuid4())))
    first, second = [
        (await chats.post("/api/conversations", headers=me)).json()["id"] for _ in range(2)
    ]
    for trip, text in ((first, "Rzym " * 50), (second, "Oslo"), (first, "Taniej")):
        url = f"/api/conversations/{trip}/messages"
        await chats.post(url, headers=me, json={"text": text})
    trips = (await chats.get("/api/conversations", headers=me)).json()
    assert [trip["id"] for trip in trips] == [first, second]
    assert trips[0]["title"] == ("Rzym " * 50)[:120]


@pytest.mark.parametrize(
    ("headers", "status"),
    [
        ({"Host": "localhost:8000"}, 200),
        ({"Host": "127.0.0.1:8000"}, 200),
        ({"Host": "[::1]:8000"}, 200),
        ({"Host": "backend:8000", "X-Forwarded-Host": "localhost:3000"}, 200),
        ({"Host": "backend:8000", "X-Forwarded-Host": "coala.example"}, 403),
        ({"Host": "coala.example"}, 403),
        ({"Host": "localhost.coala.example"}, 403),
    ],
)
async def test_without_login_only_this_computer_gets_in(client, headers, status):
    app.dependency_overrides[get_login] = LocalLogin
    assert (await client.get("/api/me", headers=headers)).status_code == status


def test_server_does_not_start_when_login_is_not_decided():
    with pytest.raises(RuntimeError):
        build_login(Settings(_env_file=None, local_without_login=False))


def test_supabase_wins_over_the_local_mode():
    config = Settings(
        _env_file=None,
        local_without_login=True,
        supabase_url=PROJECT,
        supabase_publishable_key=PUBLIC_KEY,
    )
    assert isinstance(build_login(config), SupabaseLogin)


@pytest.mark.parametrize(
    "values",
    [
        {"supabase_url": PROJECT},
        {"supabase_publishable_key": PUBLIC_KEY},
        {"invited_emails": ANNA},
        {"supabase_url": "project.supabase.co", "supabase_publishable_key": PUBLIC_KEY},
        {"supabase_url": PROJECT, "supabase_publishable_key": "sb_secret_abc"},
        {
            "supabase_url": PROJECT,
            "supabase_publishable_key": jwt.encode({"role": "service_role"}, "x" * 32),
        },
    ],
    ids=["no key", "no address", "only the list", "no https", "secret key", "old secret key"],
)
def test_wrong_settings_stop_the_server(values):
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, **values)
    assert not any(value in str(error.value) for value in values.values())


def test_invited_people_are_read_from_one_line():
    config = Settings(
        _env_file=None,
        supabase_url=f"{PROJECT}/",
        supabase_publishable_key=PUBLIC_KEY,
        invited_emails=" Anna@Example.com, olek@example.com,",
    )
    assert config.invited_emails == {ANNA, OLEK}
    assert config.supabase_url == PROJECT


@pytest.mark.parametrize(
    ("origin", "allowed"),
    [
        ("https://coala.vercel.app", True),
        ("https://coala.vercel.app.evil.com", False),
        ("https://other.vercel.app", False),
        ("http://coala.vercel.app", False),
    ],
)
async def test_only_our_website_may_ask_from_a_browser(origin, allowed):
    server = FastAPI()
    allow_website(server, ["https://coala.vercel.app"])

    @server.get("/pdf")
    async def pdf() -> Response:
        return Response(headers={"Content-Disposition": 'attachment; filename="coala.pdf"'})

    transport = httpx.ASGITransport(server)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as browser:
        before = await browser.options(
            "/pdf",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )
        answer = await browser.get("/pdf", headers={"Origin": origin})
    assert before.is_success == allowed
    assert (answer.headers.get("Access-Control-Allow-Origin") == origin) == allowed
    if allowed:
        assert answer.headers["Access-Control-Expose-Headers"] == "Content-Disposition"


@pytest.mark.parametrize("origin", ["https://coala.vercel.app/", "*", "coala.vercel.app"])
def test_an_address_the_browser_would_not_match_stops_the_server(origin):
    with pytest.raises(ValidationError, match="must look like"):
        Settings(_env_file=None, website_origins=origin)


@pytest.mark.parametrize("start", ["postgres://", "postgresql://", "postgresql+psycopg://"])
def test_address_of_the_database_as_supabase_gives_it(start):
    config = Settings(_env_file=None, database_url=f"{start}coala.ref:pass@host:5432/postgres")
    assert config.database_url == "postgresql+psycopg://coala.ref:pass@host:5432/postgres"
