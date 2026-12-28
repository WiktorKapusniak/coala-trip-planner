---
name: test-talks
description: Hold fixed test conversations with the real language model and check that it follows the rules of the app. Use after a change of prompt.py, of a tool description or of the model, and before switching models. Costs real money, so it needs the owner's consent.
---

# Test talks

The tests in `backend/tests` use a scripted model, so they cannot tell whether the real one follows
the instructions. `backend/evals/` can: eight talks, invented offers, real model.

1. **Ask for consent with an amount.** A whole run is limited to 0.10 USD. The first one cost 0.016
   with `gpt-6-luna`, and one talk is about 0.002.
   A consent is for one run, unless the owner said otherwise. Skip the question only when they have
   already agreed to this very run.
2. **Pick the talks.** For a small change run only those it concerns: `--only NAME`. The names are in
   `backend/evals/talks.py`.
3. **Run it where the key is.** The key is only in `.env` on the owner's computer, so in a session
   there (Remote Control), in a folder with the changed code:

   ```bash
   docker compose up -d db
   cd backend && uv run python -m evals.run --max-usd 0.10
   ```

   It uses its own database, `coala_evals`, and asks no source of prices. The trips and the monthly
   limits of real people are not touched. `--model stand-in` is free and shows only that the talks
   run.
4. **Read the talks** in `backend/evals/out/`, not only the list of problems. The checks see facts: the
   order of tools, the trip note, amounts that no tool gave, claims about the budget, markdown, a
   guessed gender. They do not see bad advice or a stiff tone.
5. **Before blaming the change, compare.** A model answers a little differently every time. When a
   check fails, run that one talk on `main` too, if the consent covers it.
6. **Report** the cost, what failed with the words of Coala, and what you changed because of it.

A fault found in a real conversation belongs here as a new talk or a new check, so it does not come
back. Write the talk again in your own words: real conversations never go to the repository.
