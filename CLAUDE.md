# Coala

An AI travel planner: Next.js in `frontend/`, FastAPI with a LangChain agent in `backend/`,
PostgreSQL. `README.md` says how it all works: read the section about the part you change, not the
whole file. `frontend/CLAUDE.md` has a warning about the version of Next.js.

## Rules that must not break

- **The model never states a price.** Code finds, compares and adds up prices; the model points to
  offers by number. A new tool must not let it write an amount.
- **`SYSTEM_PROMPT` in `backend/app/agent/prompt.py` is constant.** Providers charge about ten times
  less for a beginning they have already seen. Today's date, the trip note and anything else that
  changes goes in messages.
- **A silent source is not an empty answer.** When a source fails, raise `ProviderError` and let the
  screen say what could not be checked. Never return an empty list, or people read "no flights".
- **`frontend/lib/types.ts` is a copy by hand** of the models in `app/agent/chat.py`,
  `app/agent/state.py`, `app/search/schemas.py` and `app/api/`. Change both sides together, then use
  the `contract-checker` agent. `tsc` does not see a difference.
- **Old conversations stay readable.** Offers and trip notes are saved as JSON, so a new field needs a
  default, and a renamed one needs a way to read the old name.
- **A change of `app/models.py` needs a migration** in `backend/migrations/versions/`, with the next
  number.
- **One backend process.** Answers being written live in its memory (`ChatService._running`).
- **The repository is public.** Keys and personal data stay in `.env`. A new setting also goes in
  `.env.example`, without a value, and in `render.yaml` when the server needs it.

## Checks

The same as in `.github/workflows/ci.yml`. Run them before a push:

```bash
cd backend && uv sync && uv run ruff check . && uv run ruff format --check . && uv run pytest
cd frontend && npm ci && npm run lint && npm run typecheck && npm run build
```

The tests use no internet and no paid model. **Without a database many of them are skipped and the
result still looks green**, so check that pytest reports no skipped tests. On a computer with Docker:
`docker compose up -d db`. In a cloud session PostgreSQL 16 is already installed:

```bash
service postgresql start
su postgres -c "psql -c \"create role coala superuser login password 'coala'\""   # once
cd backend && TEST_DATABASE_SERVER=postgresql://coala:coala@localhost:5432 uv run pytest
```

The tests do not show how the real model follows new instructions, nor whether a source still
answers. Say so in the pull request when a change depends on it. A try with the paid model spends the
owner's money: ask first, see the skill `test-talks`. Live prices without a model:
`uv run python -m scripts.check_routes`, but rarely, because free sources block an address that asks
too much.

## Style

- Code, comments, commits and README are in plain English. Texts on the screen and errors shown to
  people are in Polish, without guessing anyone's gender.
- A comment says why, not what. Keep functions short and follow the file around them.
- README describes how things work now. Change it in the same pull request as the behaviour.
- Check a change of the look in low windows (1366×625, 1536×730) and at the size of a phone. The rules
  of the look are in `frontend/README.md`.

## Ways of working

- A new source of prices or places: skill `add-source`.
- Putting `main` on the owner's computer (WSL): skill `deploy-wsl`. The app in use lives in
  `~/coala-live`: never edit files, switch branches or restart containers there. Work in
  `~/coala-trip-planner` or in a worktree, and start its containers on other ports:
  `WEB_PORT=3010 API_PORT=8010 docker compose up`.
- After a change of the website: skill `check-screen`. After a change of the prompt, a tool description
  or the model: skill `test-talks`, which costs money and needs the owner's consent.
- Merge only when the jobs `backend` and `frontend` are green.

## Review before a merge

Sessions merge their own pull requests, so nobody else looks at them. These changes need a review
first, by a session or an agent that did not write them:

- login, invitations and who may read which conversation (`app/auth.py`, `app/api/`)
- limits and costs (`app/agent/guard.py`, `costs.py`)
- `SYSTEM_PROMPT` and descriptions of tools
- migrations
- more than 300 changed lines without tests and lock files

Use the skill `code-review` at the level `medium`, and for new handling of errors also the agent
`silent-failure-hunter` from `pr-review-toolkit`. This rule is the owner's standing consent for that
one agent. Give the reviewer the diff and the rules at the top of this file. Fix what is confirmed,
and write in the pull request what the review found and what was left as it is. A small change of a
text, a style or a document needs no review.
