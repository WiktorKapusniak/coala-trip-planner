"""Goes through the API and a real database. Needs `docker compose up -d db`."""

import httpx
import pytest

from app import db
from app.api.search import get_engine
from app.main import app
from tests.conftest import FakeTool, load
from tests.test_engine import engine
from tests.test_trivago import NOTHING


@pytest.fixture
async def client(database):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
        yield client
    app.dependency_overrides.clear()
    await db.engine.dispose()


async def test_saved_offer_can_be_read_back(client):
    fake = engine(FakeTool(), FakeTool(load("trivago_barcelona.json"), NOTHING, NOTHING))
    app.dependency_overrides[get_engine] = lambda: fake
    question = {"destination": "Barcelona", "check_in": "2027-05-08", "check_out": "2027-05-15"}
    response = await client.post("/api/search/stays", json=question)
    assert response.status_code == 200
    body = response.json()
    assert body["search_id"]
    offer = body["offers"][0]
    assert offer["total_price"] == "5451.00" or float(offer["total_price"]) == 5451
    saved = await client.get(f"/api/offers/{offer['id']}")
    assert saved.json() == offer


async def test_missing_offer(client):
    response = await client.get("/api/offers/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404
