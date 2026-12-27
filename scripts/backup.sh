#!/bin/sh
# Copies the online database to backups/ on this computer. Free Supabase keeps no copies of its own.
# Needs Docker and CLOUD_DATABASE_URL in .env. To restore: README, "Put it on the internet".
# The database on this computer has its own copies: docker-compose.live.yml, "backup".
set -eu
cd "$(dirname "$0")/.."

SOURCE_URL=$(sed -n 's/^CLOUD_DATABASE_URL=//p' .env)
export SOURCE_URL
[ -n "$SOURCE_URL" ] || { echo "CLOUD_DATABASE_URL is missing in .env" >&2; exit 1; }

mkdir -p backups
chmod 700 backups
# The address holds the password, so it goes in a variable and not in the list of processes.
docker run --rm -e SOURCE_URL -v "$PWD/scripts/dump.sh:/dump.sh:ro" -v "$PWD/backups:/backups" \
  postgres:18 sh /dump.sh online --schema=coala
