---
name: check-screen
description: Check how a change of the website looks and fits, in three window sizes, with saved conversations and without the server or a paid model. Use after changing anything in frontend/components, frontend/app or globals.css, before the pull request.
---

# Check the screen

The owner works in a low window and has complained that nothing fits. The rule: on a computer the main
button of every step is in sight without scrolling, from 1366×625 up.

1. **Start the website alone.** It needs no server, because the script answers in its place:

   ```bash
   cd frontend && npm run dev -- -p 3010        # in the background
   ```

2. **Take the pictures**: every saved screen, the start and the list of saved trips,
   in 1366×625, 1536×730 and on a phone.

   ```bash
   node .claude/skills/check-screen/screens.cjs --out /tmp/screens
   ```

   It says `WRONG` when the main button is below the edge, the page is too wide or the page throws an
   error. It needs Playwright, which a cloud session has. On another computer:
   `npm install --prefix /tmp/pw playwright && npx --prefix /tmp/pw playwright install chromium`, and
   run the script with `NODE_PATH=/tmp/pw/node_modules`.
3. **Look at the pictures of the changed screens yourself.** The script measures only what can be
   measured. Look for cut words, uneven gaps, text hard to read on a photo, and two yellow buttons
   next to each other. The rules of the look are in `frontend/README.md`.
4. **When the change needs a screen that is not saved**, such as a new kind of card, make one. Every
   test talk (`backend/evals/run.py`) leaves its screens in `evals/out/`. Copy the smallest one that
   shows the change to `views/` in this folder. Only invented offers go there, never a real
   conversation: the repository is public.
5. In the pull request say which sizes you looked at and add the most important picture if the look
   changed.
