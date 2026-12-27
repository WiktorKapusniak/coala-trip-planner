---
name: deploy-wsl
description: Put the newest main in the Coala app that runs on the owner's computer (WSL, Docker, localhost:3000). Use after merging a pull request that changes the app, or when asked to deploy, update or restart the local app.
---

# Deploy to the owner's computer

The app the owner uses runs in WSL, in `~/coala-trip-planner`, with `docker compose`. `scripts/deploy.sh`
does all the steps. This skill says when to run it and what to do when it stops.

1. **Be on the right computer.** The script works only in a session that runs in that folder. A cloud
   session has no access to it: start a session on the owner's computer first (Remote Control), and
   give it this skill's name and the number of the merged pull request.
2. **Check that main is green.** The jobs `backend` and `frontend` have passed on the newest commit.
3. **Run it** with a timeout of 10 minutes:

   ```bash
   scripts/deploy.sh
   ```

   It waits until nobody has used the chat for 3 minutes, pulls `main`, rebuilds the containers and
   checks that the server and the website answer. New migrations run when the backend starts.
4. **Look at the change itself.** An answer from `/health` proves only that the server started. Open
   what the pull request changed, or call its endpoint. Do not send messages to the agent only to
   test: they cost money.
5. **Report** the commit that runs now, what you checked, and what the owner has to do, such as
   refreshing the page.

## When it stops

| What it says | What to do |
| --- | --- |
| `Somebody used the chat` or `Another deployment is running` (code 2) | Nothing was changed. Try again later, with longer and longer breaks. Never use `--now` to get around it: that is only for the owner to ask for. |
| `This folder is on ...` or `has changes` | Another session is working there. Do not switch the branch, stash or discard anything. Find out whose work it is. |
| `does not answer` | Read the logs it printed. When the new version is broken, tell the owner, and fix it with a pull request. |
| The build fails | The old containers still run, but the backend may have loaded the new code from the folder. Fix it soon or tell the owner. Running the script again is safe. |
| Docker does not run | Docker Desktop has to be started in Windows. Ask the owner; restarting it stops their other projects too. |

Never run `docker compose down -v`: it deletes the database with all conversations and trips. Leave
containers of other sessions alone, such as `coala-test-*`.
