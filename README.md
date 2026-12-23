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
- [x] **2. Agent and chat**: LangChain, trip note, spending limits, first screen with offer cards
- [ ] **3. Accounts**: Google login by invitation, trip history and editing
- [ ] **4. Look and PDF**: glass interface in white and yellow, map, mobile, export
- [ ] **5. Extras**: Apple login, price alerts, sharing and voting

The API has no login yet, so run it only on your own computer until stage 3.

## Run it

You need Docker.

```bash
docker compose up --build
```

Open <http://localhost:3000> for the chat. The server's own test page is at
<http://localhost:8000/docs>. Saving a file reloads the running app. After changing packages or
migrations run the command again.

## Connect a language model

Without a key the app uses a free stand-in. Its searches and prices are real, but it understands
only sentences like `Warszawa - Barcelona, 2027-05-08 do 2027-05-15, 2 osoby, 5000 zł`.

```bash
cp .env.example .env      # then paste one key into .env
docker compose up -d
```

| Key in `.env` | Model used by default | Cost of 1M tokens in / out |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | Claude Haiku 5.5 | 0.10 / 0.50 USD |
| `OPENAI_API_KEY` | GPT-6 Luna | 0.10 / 0.50 USD |
| `GOOGLE_API_KEY` | Gemini 3.5 Flash-Lite | free tier, for your own tests only |

`AI_MODEL` picks another model, for example `anthropic:claude-sonnet-5-6`. A model must have its
price in `backend/app/agent/costs.py`, because the spending limits depend on it.

## How the agent works

1. `update_trip_brief` writes what you say in the trip note: from, to, dates, people, budget.
2. `search_offers` runs the search engine for that note and gives every offer a short number.
3. `propose_trip` shows three variants. Code picks the cheapest. The model points to the other two
   by number, and the prices and links on the cards come from the database.

The limits: 8 model calls for one message, 60,000 tokens in one conversation, and 20 USD a month
for everybody or 3 USD for one person. The cost of each call is saved in the `model_calls` table.
The amount is checked before a call, so the last one can go slightly over the limit.

## Search endpoints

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

**Second flight source (optional, recommended).** Get a key at [serpapi.com](https://serpapi.com)
and put `SERPAPI_API_KEY=...` in `.env`. A return search uses two of the 250 free requests a month,
or four when the agent also has to ask for direct flights.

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

## Work on the code

You need [uv](https://docs.astral.sh/uv/).

```bash
docker compose up -d db
cd backend
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

```bash
uv run pytest                              # no internet, no paid model, its own database
uv run ruff check . && uv run ruff format .
uv run python -m scripts.check_routes      # ten real searches with live prices
```

| Path in `backend/` | Role |
| --- | --- |
| `app/agent/graph.py` | Puts the agent together: model, tools, limits, memory |
| `app/agent/tools.py` | The three things the model can do |
| `app/agent/finder.py` | Searches for a trip note and builds the three variants |
| `app/agent/guard.py`, `costs.py` | Limits and prices of the models |
| `app/search/engine.py` | Asks the sources, compares, sorts |
| `app/search/providers/` | One file per source, so each can be replaced |
| `app/search/schemas.py` | What a question and an offer look like |
| `app/api/` | Web addresses of the API |
| `app/models.py`, `migrations/` | Database tables and their changes |

The website is described in [`frontend/README.md`](frontend/README.md).
