#!/bin/bash
# The caller holds an exclusive VM lock and supplies the runtime credentials via env.
set -euo pipefail
umask 077
: "${GITHUB_CLIENT_ID:?}" "${GITHUB_CLIENT_SECRET:?}" "${CODEVERDICT_PROXY_TOKEN:?}" "${APP_ORIGIN:?}"
state=/var/lib/codeverdict
mkdir -p "$state"
for i in {1..35}; do
  if docker info >/dev/null 2>&1; then break; fi
  sleep 1
done
docker info >/dev/null
release=$(printf '%s\n' "$1" "$APP_ORIGIN" "$GITHUB_CLIENT_ID" "$CODEVERDICT_PROXY_TOKEN" | sha256sum)
ready() {
  # A previous worker's heartbeat may still be fresh during a restart.
  docker top cv-worker -eo pid,comm 2>/dev/null | awk '$2 ~ /^python/ {alive=1} END {exit !alive}' &&
    curl --max-time 5 -fsS http://127.0.0.1:8000/api/v1/ready >/dev/null 2>&1
}
if [[ "$(cat "$state/current" 2>/dev/null || true)" == "$release" ]] && ready; then
  exit 0
fi
for key in admin app; do
  if [[ ! -s "$state/$key" ]]; then openssl rand -hex 32 > "$state/$key"; fi
done
export POSTGRES_PASSWORD="$(cat "$state/admin")" APP_DB_PASSWORD="$(cat "$state/app")"
export POSTGRES_PORT=5432 QDRANT_PORT=6333 POSTGRES_DB=codeverdict POSTGRES_USER=codeverdict
export CODEVERDICT_PUBLIC=1 CODEVERDICT_RELEASE=1
database() {
  if docker container inspect cv-db >/dev/null 2>&1; then
    docker start cv-db
  else
    docker run -d --name cv-db --network=host -e POSTGRES_USER -e POSTGRES_PASSWORD -e POSTGRES_DB \
      -v "$state/postgres:/var/lib/postgresql/data" postgres:17.9-alpine -c listen_addresses=127.0.0.1
  fi
}
vectors() {
  if docker container inspect cv-vectors >/dev/null 2>&1; then
    docker start cv-vectors
  else
    docker run -d --name cv-vectors --network=host -e QDRANT__SERVICE__HOST=127.0.0.1 \
      -e QDRANT__TELEMETRY_DISABLED=true -v "$state/vectors:/qdrant/storage" qdrant/qdrant:v1.15.4
  fi
}
echo "Starting local storage and checking images"
database & db=$!
vectors & vec=$!
if [[ "$(cat "$state/images" 2>/dev/null || true)" != "$1" ]] ||
   ! docker image inspect codeverdict-scanners:1 cv-service:1 >/dev/null 2>&1; then
  docker build --network=host -t codeverdict-scanners:1 scanners & scanner=$!
  docker build --network=host -t cv-service:1 -f release/sandbox/Dockerfile .
  wait "$scanner"
  echo "$1" > "$state/images"
fi
wait "$db"
wait "$vec"
for i in {1..40}; do
  if docker exec cv-db pg_isready -h 127.0.0.1 -U codeverdict >/dev/null &&
     curl -fsS http://127.0.0.1:6333/readyz >/dev/null 2>&1; then break; fi
  sleep 1
done
echo "Updating the database and starting services"
for name in cv-worker cv-api; do
  if docker container inspect "$name" >/dev/null 2>&1; then docker rm -f "$name" >/dev/null; fi
done
safe=(--network=host --read-only --cap-drop=ALL --security-opt=no-new-privileges
      --tmpfs=/tmp:rw,noexec,nosuid,nodev,size=32m --log-opt max-size=1m --log-opt max-file=2)
docker run --rm "${safe[@]}" -e POSTGRES_PORT -e POSTGRES_PASSWORD -e APP_DB_PASSWORD -e QDRANT_PORT \
  cv-service:1 sh -ec 'python -m alembic upgrade head && python scripts/runtime_role.py && python -m codeverdict_storage.init_vectors'
export POSTGRES_USER=codeverdict_app POSTGRES_PASSWORD="$APP_DB_PASSWORD"
# Only the fixed worker has Docker access. Never pass the socket to the API or to a scan.
docker run -d "${safe[@]}" --name cv-worker --group-add "$(stat -c %g /var/run/docker.sock)" \
  -v /var/run/docker.sock:/var/run/docker.sock cv-service:1
docker run -d "${safe[@]}" --name cv-api cv-service:1
# Set OAuth secrets just for the server processes. Keep them out of container configuration.
common=(-e GITHUB_CLIENT_ID -e GITHUB_CLIENT_SECRET -e POSTGRES_PORT)
docker exec -d "${common[@]}" -e APP_DB_PASSWORD -e CODEVERDICT_VERCEL_SANDBOX=1 cv-worker python scripts/worker.py --public --settings /dev/null
docker exec -d "${common[@]}" -e CODEVERDICT_PROXY_TOKEN -e CODEVERDICT_VERCEL_SANDBOX=1 -e APP_ORIGIN -e POSTGRES_USER \
  -e POSTGRES_PASSWORD -e QDRANT_PORT -e CODEVERDICT_RELEASE -e CODEVERDICT_PUBLIC \
  cv-api python -m uvicorn codeverdict_api.main:app --host 0.0.0.0 --port 8000 \
  --no-access-log --no-server-header --no-proxy-headers --limit-concurrency 64
for i in {1..35}; do
  if ready; then
    echo "$release" > "$state/current"
    echo "CodeVerdict ready"
    exit 0
  fi
  sleep 1
done
echo "Readiness check failed" >&2
exit 1
