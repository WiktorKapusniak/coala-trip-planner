---
name: deploy-wsl
description: Put the newest main in the Coala app that runs on the owner's computer (WSL, Docker, localhost:3000). Use after merging a pull request that changes the app, or when asked to deploy, update or restart the local app.
---

# Deploy to the owner's computer

The app the owner uses runs in WSL from its own folder, `~/coala-live`, with
`docker-compose.live.yml`. The code is inside the images, so work in `~/coala-trip-planner` does not
touch it. `scripts/deploy.sh` does all the steps. This skill says when to run it and what to do when
it stops.

1. **Be on the right computer.** The script works only in a session on the owner's computer. A cloud
   session has no access to it: start one there first (Remote Control, folder
   `~/coala-trip-planner`), and give it this skill's name and the number of the merged pull request.
2. **Check that main is green.** The jobs `backend` and `frontend` have passed on the newest commit.
3. **Run it** with a timeout of 10 minutes:

   ```bash
   ~/coala-live/scripts/deploy.sh
   ```

   It pulls `main`, builds it next to the running version and checks that it loads. Then it waits
   until nobody has used the chat for 3 minutes, copies the database to `~/coala-live/backups/`,
   changes the containers and checks that the website and the server answer. New migrations run when
   the backend starts.
4. **Look at the change itself.** An answer from `/health` proves only that the server started. Open
   what the pull request changed, or call its endpoint. Do not send messages to the agent only to
   test: they cost money.
5. **Report** the commit that runs now, what you checked, and what the owner has to do, such as
   refreshing the page.

## When it stops

| What it says | What to do |
| --- | --- |
| `Somebody used the chat` or `Another deployment is running` (code 2) | The old version still runs. Try again later, with longer and longer breaks. Never use `--now` to get around it: that is only for the owner to ask for. |
| `is on ...` or `has changes` | Nobody should work in `~/coala-live`. Do not stash or discard anything. Find out whose work it is. |
| The build fails, or `The new version is broken` | The old version still runs. Fix it with a pull request. |
| `does not start` or `does not answer` | The app is down. Read the logs it printed and tell the owner. The last version that worked is in `~/coala-live/.git/deployed`; a pull request that reverts the bad one brings it back. A database that a migration broke comes back from the newest `backups/deploy-*.dump`: README, "Keep one running for everyday use". |
| Docker does not run | Docker Desktop has to be started in Windows. Ask the owner; restarting it stops their other projects too. |

Never delete the volume `coala-live-db`: it holds all conversations and trips. Leave containers of other sessions alone, such as `coala-test-*`.
