#!/bin/sh
# Puts the newest main in the app that runs on this computer with Docker.
# The backend reloads when files change, so even "git pull" breaks an answer that is being written.
# This script waits for a quiet moment first. Exit code 2: somebody is still talking, try later.
#
# Usage: scripts/deploy.sh [--now]     --now does not wait
set -eu
cd "$(dirname "$0")/.."

QUIET_MINUTES=3 # longer than the longest search between two answers of the model
WAIT_SECONDS=${WAIT_SECONDS:-480}

[ "${1:-}" = "" ] || [ "$1" = "--now" ] || { echo "Unknown option: $1" >&2; exit 1; }

# Two deployments at once would build different versions on top of each other.
exec 9> .git/deploy.lock
flock -n 9 || { echo "Another deployment is running" >&2; exit 2; }

branch=$(git branch --show-current)
[ "$branch" = main ] || { echo "This folder is on '$branch', not on main" >&2; exit 1; }
[ -z "$(git status --porcelain --untracked-files=no)" ] || {
  echo "This folder has changes that are not committed:" >&2
  git status --short --untracked-files=no >&2
  exit 1
}

# Every message moves updated_at, and every step of an answer adds a model call.
recent_activity() {
  docker compose exec -T db psql -U coala -d coala -tAc "
    select count(*) from (
      select updated_at as at from conversations union all select created_at from model_calls
    ) as activity where at > now() - interval '$QUIET_MINUTES minutes'" < /dev/null
}

if [ "${1:-}" != "--now" ] && [ -n "$(docker compose ps --status running -q backend)" ]; then
  waited=0
  while active=$(recent_activity) && [ "$active" != 0 ]; do
    [ "$waited" -lt "$WAIT_SECONDS" ] || {
      echo "Somebody used the chat in the last $QUIET_MINUTES minutes. Nothing was changed." >&2
      exit 2
    }
    [ "$waited" -gt 0 ] || echo "Somebody is using the chat, waiting for $QUIET_MINUTES quiet minutes"
    sleep 20
    waited=$((waited + 20))
  done
  # An error of the database must not look like silence.
  [ "$active" = 0 ] || { echo "Could not check if somebody is using the chat" >&2; exit 1; }
fi

before=$(git rev-parse --short HEAD)
git pull --ff-only --quiet origin main
echo "Code: $before -> $(git log -1 --format='%h %s')"

docker compose up -d --build

# The packages of the website are in a volume that outlives a new image. -V takes them from the image
# again, but it also starts containers anew when nothing changed, so it is only for new packages.
# Compared with the last version that worked, not with the last pull: that one could have failed.
last=$(cat .git/deployed 2> /dev/null || true)
if [ -z "$last" ] || ! git diff --quiet "$last" HEAD -- frontend/package-lock.json frontend/Dockerfile
then
  docker compose up -d --no-deps -V frontend
fi

answers() {
  curl --silent --fail --output /dev/null --max-time 10 "$1"
}

# The first page is compiled after the start, so the website may need a minute.
for address in http://localhost:8000/health http://localhost:3000; do
  tries=0
  until answers "$address"; do
    tries=$((tries + 1))
    [ "$tries" -lt 40 ] || {
      echo "$address does not answer. The end of the logs:" >&2
      docker compose logs --tail 40 backend frontend >&2
      exit 1
    }
    sleep 3
  done
  echo "$address answers"
done

git rev-parse HEAD > .git/deployed
