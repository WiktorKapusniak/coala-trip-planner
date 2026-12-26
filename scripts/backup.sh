#!/bin/sh
# Copies the online database to backups/ on this computer. Free Supabase keeps no copies of its own.
# Needs Docker and CLOUD_DATABASE_URL in .env. To restore: README, "Put it on the internet".
set -eu
cd "$(dirname "$0")/.."

CLOUD_DATABASE_URL=$(sed -n 's/^CLOUD_DATABASE_URL=//p' .env)
export CLOUD_DATABASE_URL
[ -n "$CLOUD_DATABASE_URL" ] || { echo "CLOUD_DATABASE_URL is missing in .env" >&2; exit 1; }

mkdir -p backups
chmod 700 backups
file="backups/coala-$(date +%Y-%m-%d-%H%M).dump"
# The address holds the password, so it goes in a variable and not in the list of processes.
# A copy that broke off must not look like a good one, so the name is given at the end.
docker run --rm -e CLOUD_DATABASE_URL postgres:18 \
  sh -c 'pg_dump --format=custom --no-owner --schema=coala "$CLOUD_DATABASE_URL"' > "$file.part"
mv "$file.part" "$file"
echo "$file, $(du -h "$file" | cut -f1)"

# The newest 14 stay.
ls -1t backups/coala-*.dump | tail -n +15 | xargs -r rm --
