#!/bin/sh
# Runs inside a postgres:18 container, with the address of a database in SOURCE_URL.
#   dump.sh NAME [options of pg_dump]   one copy in /backups/NAME-DATE.dump, the newest 14 stay
#   dump.sh every-day                   a copy called "daily" whenever the last one is a day old
set -eu

copy() {
  name=$1
  shift
  file="/backups/$name-$(date +%Y-%m-%d-%H%M%S).dump"
  # A copy that broke off must not look like a good one, so the name is given at the end.
  trap 'rm -f "$file.part"' EXIT
  pg_dump --format=custom --no-owner "$@" --file="$file.part" "$SOURCE_URL"
  mv "$file.part" "$file"
  echo "$(date +%Y-%m-%dT%H:%M:%S%z) $file, $(du -h "$file" | cut -f1)"
  ls -1t /backups/"$name"-*.dump | tail -n +15 | xargs -r rm --
}

if [ "$1" != every-day ]; then
  copy "$@"
  exit
fi

# Asks every hour instead of sleeping a day: a computer that slept would shift the copies.
while :; do
  if [ -z "$(find /backups -name 'daily-*.dump' -mmin -1430)" ]; then
    # As another process, so a failed copy does not end this one.
    sh "$0" daily || echo "$(date +%Y-%m-%dT%H:%M:%S%z) NO COPY, next try in an hour" >&2
  fi
  sleep 3600
done
