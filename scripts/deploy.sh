#!/bin/sh
# Puts the newest main in the Coala that people use on this computer: docker-compose.live.yml.
# It lives in its own folder, ~/coala-live or COALA_LIVE, and this script always works there, from
# whichever folder it is started. README, "Keep one running for everyday use".
#
# The new version is built next to the running one. Only then the script waits for a quiet moment,
# copies the database and changes the containers. Exit code 2: somebody is still talking, try later.
#
# Usage: scripts/deploy.sh [--now]     --now does not wait
set -eu

[ "${1:-}" = "" ] || [ "$1" = "--now" ] || { echo "Unknown option: $1" >&2; exit 1; }

live=${COALA_LIVE:-$HOME/coala-live}
[ -d "$live/.git" ] || { echo "There is no $live. README says how to make it." >&2; exit 1; }
cd "$live"

QUIET_MINUTES=3 # longer than the longest search between two answers of the model
WAIT_SECONDS=${WAIT_SECONDS:-480}
# Without them an image built from the same files is the same image, so its container stays.
export BUILDX_NO_DEFAULT_ATTESTATIONS=1

compose() {
  docker compose -f docker-compose.live.yml "$@"
}

# Two deployments at once would build different versions on top of each other.
exec 9> .git/deploy.lock
flock -n 9 || { echo "Another deployment is running" >&2; exit 2; }

branch=$(git branch --show-current)
[ "$branch" = main ] || { echo "$live is on '$branch', not on main" >&2; exit 1; }
[ -z "$(git status --porcelain --untracked-files=no)" ] || {
  echo "$live has changes that are not committed:" >&2
  git status --short --untracked-files=no >&2
  exit 1
}
[ -f .env ] || { echo "There is no $live/.env with the keys" >&2; exit 1; }

before=$(git rev-parse --short HEAD)
git pull --ff-only --quiet origin main
echo "Code: $before -> $(git log -1 --format='%h %s')"
compose build --quiet
# A version that cannot even load must not replace one that works.
compose run --rm --no-deps -T backend python -c "import app.main" < /dev/null || {
  echo "The new version is broken. The old one still runs." >&2
  exit 1
}

running() {
  [ -n "$(compose ps --status running -q "$1")" ]
}

# Every message moves updated_at, and every step of an answer adds a model call.
recent_activity() {
  compose exec -T db psql -U coala -d coala -tAc "
    select count(*) from (
      select updated_at as at from conversations union all select created_at from model_calls
    ) as activity where at > now() - interval '$QUIET_MINUTES minutes'" < /dev/null
}

if [ "${1:-}" != "--now" ] && running backend; then
  waited=0
  while active=$(recent_activity) && [ "$active" != 0 ]; do
    [ "$waited" -lt "$WAIT_SECONDS" ] || {
      echo "Somebody used the chat in the last $QUIET_MINUTES minutes. The old version still runs." >&2
      exit 2
    }
    [ "$waited" -gt 0 ] || echo "Somebody is using the chat, waiting for $QUIET_MINUTES quiet minutes"
    sleep 20
    waited=$((waited + 20))
  done
  # An error of the database must not look like silence.
  [ "$active" = 0 ] || { echo "Could not check if somebody is using the chat" >&2; exit 1; }
fi

mkdir -p backups logs
chmod 700 backups logs
docker volume create coala-live-db > /dev/null
if running db; then
  # The migrations of the new version start with it, so a copy has to be ready before.
  compose run --rm --no-deps -T backup deploy < /dev/null
fi
if running backend; then
  # A new container starts with an empty log.
  compose logs --no-color --no-log-prefix backend > "logs/backend-$(date +%Y-%m-%d-%H%M%S).log"
  ls -1t logs/backend-*.log | tail -n +15 | xargs -r rm --
fi

compose up -d --wait --wait-timeout 180 || {
  echo "The new version does not start. The end of the logs:" >&2
  compose logs --tail 40 backend frontend >&2
  echo "The last version that worked: $(cat .git/deployed 2> /dev/null || echo unknown)" >&2
  exit 1
}
# Through the website to the server, the same way as a browser. No proxy between them.
address="http://localhost:${WEB_PORT:-3000}"
for path in / /api/login; do
  curl --silent --fail --output /dev/null --noproxy localhost --max-time 30 \
    --retry 10 --retry-delay 2 --retry-all-errors "$address$path" || {
    echo "$address$path does not answer" >&2
    exit 1
  }
done
echo "$address works"
git rev-parse HEAD > .git/deployed

# Images of older versions, only of this app.
docker image prune --force --filter label=com.docker.compose.project=coala-live > /dev/null
