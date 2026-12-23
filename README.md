# Coala — AI travel planner

Coala plans trips in a chat: you say where you live, when you can go and what you can spend, and it
proposes flights, a place to stay and a plan for each day, with links to book. It is a private app
for invited people.

**The core rule:** the language model talks and plans, ordinary code finds and compares prices. The
model never states a price from memory; it points to an offer saved in the database.

```text
Next.js  ──►  FastAPI  ──►  agent (LangChain)  ──►  search engine  ──►  Kiwi (MCP): flights
   │             │                                   compares, sorts     Trivago (MCP): stays
Google login     └──►  PostgreSQL: trips, chats, offers                  SerpApi: second flight price
(Supabase)                                                               Airbnb: a ready search link
```

## Status

- [x] **1. Search engine**: flights, stays, both together, offers saved in the database
- [ ] **2. Agent and chat**: LangChain, trip state, first screen with offer cards
- [ ] **3. Accounts**: Google login by invitation, spending limits, trip history and editing
- [ ] **4. Look and PDF**: glass interface in white and yellow, map, mobile, export
- [ ] **5. Extras**: Apple login, price alerts, sharing and voting

The API has no login yet, so run it only on your own computer until stage 3.

## Run it

You need Docker.

```bash
docker compose up --build
```

Open <http://localhost:8000/docs>: every endpoint can be tried out from that page.

| Endpoint | What it does |
| --- | --- |
| `POST /api/search/flights` | Cheapest flights, also on nearby dates and from up to 3 cities |
| `POST /api/search/stays` | Cheapest places to stay |
| `POST /api/search/trips` | Cheapest flight and stay together |
| `GET /api/offers/{id}` | An offer found earlier |

Example body for `/api/search/trips`:

```json
{
  "flight": {
    "origins": ["Warszawa"],
    "destination": "Rzym",
    "departure_date": "2027-05-08",
    "return_date": "2027-05-15",
    "flex_days": 3,
    "adults": 2,
    "cabin_bags": 1
  },
  "min_rating": "8.0"
}
```

**Second flight source (optional, recommended).** Get a key at [serpapi.com](https://serpapi.com),
then put `SERPAPI_API_KEY=...` in a `.env` file next to `docker-compose.yml`. A return search uses
two of the 250 free requests a month. The `.env` file is ignored by git.

## How the search finds low prices

- **Place names** are translated first. Kiwi reads the Polish "Rzym" as Tobago, so it gets "Rome",
  and offers to a wrong city are dropped.
- **Dates**: `flex_days` moves the whole trip and keeps its length. The exact dates are always
  asked about as well.
- **Bags** are part of the question, because the cheapest flight with a bag is often another one.
- **Stays**: one Trivago request returns popular hotels, not the cheapest. The engine keeps asking
  for "anything cheaper" until there is nothing left. `price_floor_confirmed` says if it got there.
- **Trips** compare sums: the cheapest flight can force a more expensive stay.
- **Not included yet**: the ride from the airport, city tax and meals.

"Cheapest" means the lowest price in the sources checked at the time in `checked_at`.

## Work on the backend

You need [uv](https://docs.astral.sh/uv/).

```bash
docker compose up -d db
cd backend
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

```bash
uv run pytest                              # does not use the internet
uv run ruff check . && uv run ruff format .
uv run python -m scripts.check_routes      # ten real searches with live prices
```

| Path in `backend/` | Role |
| --- | --- |
| `app/search/engine.py` | Asks the sources, compares, sorts |
| `app/search/providers/` | One file per source, so each can be replaced |
| `app/search/schemas.py` | What a question and an offer look like |
| `app/api/` | Web addresses of the API |
| `app/models.py`, `migrations/` | Database tables and their changes |

The frontend is still the empty Next.js starter in `frontend/`.
