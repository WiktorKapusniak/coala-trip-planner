---
name: add-source
description: Add or replace an outside source of data in Coala, such as flights, stays, trains, cars, tours, campsites or photos (an MCP server or a web API). Use before writing any code for a new provider, and when choosing between sources.
---

# Add a source of data

Work in this order. The first two steps often end the task, and then no code is wasted.

## 1. Is it allowed?

Find the terms of use of the source itself, not of a directory that lists it, and read what they say
about automated questions, saving the data, showing prices next to others, and naming the source. Then
look at what was already refused, in the project memory (when you have it) and in `README.md`.

- Terms that forbid automated questions end it. Rome2Rio, Expedia and SlickTrip were refused for this.
- A server that blocks this app (403) wants no such questions. Never change the User-Agent or the
  address to get around it. OctoTrip was dropped for this.
- A licence or a link that has to be shown goes on the card and in the PDF (see OpenVan).

## 2. Is it any good?

Ask the live source a few times, by hand and slowly, about real trips from Poland:

- Does it know the places and dates that matter here, also small towns and Polish names?
- Is the price for the group or for one person, with or without fees, and in which currency? Compare
  it with the seller's own page. Trivago gives some hostels the price of one bed as if for the group.
- What does it answer when it finds nothing, when the question is wrong, and when it is overloaded?
  These three must be told apart.
- What is the limit of questions? If nobody says, assume a low one.

Tell the owner what you found, and what the source does not cover, before you build on it.

## 3. Code

| Where | What |
| --- | --- |
| `backend/app/search/providers/<name>.py` | One class with the whole source in it. The first lines of the file say what it gives, under which terms and with which limits. `car_rental_brain.py` is a good example for MCP, `openvan.py` for a web API. |
| `app/search/schemas.py` | The question and the offer. Use the existing ones when they fit. New fields need defaults, because old offers are saved as JSON. |
| `app/config.py` | `use_<name>: bool`, and the address or the key. Every source can be switched off, and the rest works without it. |
| `app/main.py` | `open_engine` builds it, or passes `None` when it is off. |
| `app/search/engine.py`, `rides.py`, `tours.py` or `roads.py` | Asks it together with the others. |
| `.env.example` | The switch or the key, with one line about it. A key goes in `render.yaml` too, with `sync: false`. |
| `frontend/lib/types.ts` and the card, `backend/app/pdf/` | Only when people see something new. The PDF shows the same as the card. |

Rules for the class:

- **A failure raises `ProviderError`, with a text in Polish.** It never looks like "nothing found". On
  27 December 2026 Kiwi blocked the app, the code swallowed the errors, and Coala said that there were
  no flights. The caller adds the failure to what could not be checked, and the other sources go on.
- **Protect the source and yourself:** a limit of questions at a time, a `TimedCache`, a timeout, and
  a `Breaker` when it is asked many times in one search. Count how many questions one search sends,
  above all for a route through several towns.
- Do not trust the answer. Check that the city, the dates and the number of people are the ones you
  asked about, and drop the offers that do not match.
- Prices are `Decimal`, for the whole group, in PLN (`nbp.py` has the rates). An estimate is marked as
  one.
- Only reading tools. Never call a tool that books, pays or publishes.

## 4. Tests

- Save one real answer in `backend/tests/fixtures/`, shortened and without personal data. Tests never
  ask the internet.
- Cover: a good answer, nothing found, a failure of the source, an answer about another city or date,
  and the source switched off.
- With the source failing, the whole search must still give an answer and say what is missing.

## 5. Before the pull request

- `README.md`: the diagram at the top, what the source gives, its limits and its switch.
- Run the checks from `CLAUDE.md`, and `contract-checker` when `types.ts` or a model changed.
- One live search through the engine. In the pull request say what was tried live, how many questions
  a search takes, and what was not checked.
- Save in the project memory (when you have it) why the source was chosen or refused.
