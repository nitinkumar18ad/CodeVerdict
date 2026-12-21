#!/usr/bin/env bash
# Run under the sandbox administrator with no request parameters.
set -euo pipefail
umask 077
root=/mnt/codeverdict-backups
mountpoint -q "$root" || exit 10
exec 8>/run/cv-boot.lock
flock -w 45 8
curl -fsS --max-time 8 http://127.0.0.1:8000/api/v1/ready >/dev/null
mkdir -p "$root/postgres"
cd "$root/postgres"
day=$(date -u +%F)
verify() {
  local name=$1 expected
  expected=$(basename "$name" .dump | cut -d- -f4)
  [[ "$expected" =~ ^[0-9a-f]{64}$ ]] && echo "$expected  $name" | sha256sum --check --status
}
shopt -s nullglob
for saved in "$day"-*.dump; do
  if verify "$saved"; then exit 0; fi
done
# No database roles, session tokens, worker heartbeats or derived search index.
# A failed write must leave the previous verified archives intact.
tmp=$(mktemp .pending.XXXXXXXX)
db() { docker exec -i cv-db "$@"; }
scratch="cv_check_$(openssl rand -hex 10)"
created=no
cleanup() {
  rm -f -- "$tmp"
  if [[ "$created" == yes ]]; then db dropdb -U codeverdict "$scratch"; fi
}
trap cleanup EXIT
(ulimit -f 65536
 db pg_dump -U codeverdict -Fc --no-privileges --no-owner --lock-wait-timeout=5s \
   --exclude-table-data=public.web_sessions --exclude-table-data=public.web_workers \
   --exclude-table-data=public.search_chunks codeverdict > "$tmp")
test -s "$tmp"
hash=$(sha256sum "$tmp" | cut -d' ' -f1)
db createdb -U codeverdict -T template0 "$scratch"
created=yes
db pg_restore -U codeverdict -d "$scratch" --no-owner --no-privileges --exit-on-error < "$tmp"
db psql -X -U codeverdict -d "$scratch" -v ON_ERROR_STOP=1 -Atc \
  "SELECT count(*) FROM alembic_version WHERE NOT EXISTS (SELECT 1 FROM web_sessions)
    AND NOT EXISTS (SELECT 1 FROM web_workers) AND to_regclass('public.web_runs') IS NOT NULL" |
  grep -qx 1
db dropdb -U codeverdict "$scratch"
created=no
final="$day-$hash.dump"
mv -- "$tmp" "$final"
verify "$final"
# ISO dates sort oldest first. Only prune after a verified, restorable write.
archives=(????-??-??-*.dump)
for ((i=0; i<${#archives[@]}-7; i++)); do
  rm -f -- "${archives[i]}"
done
