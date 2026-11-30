#!/usr/bin/env bash
set -Eeuo pipefail
cd ~/ospulse
test -f .env
test -f compose.yaml
tag=$1
backend_id=$2
frontend_id=$3
[[ "$tag" =~ ^local-sha-[a-f0-9]{40}$ ]]
[[ "$backend_id" =~ ^sha256:[a-f0-9]{64}$ && "$frontend_id" =~ ^sha256:[a-f0-9]{64}$ ]]
exec 9>.deploy.lock
flock -n 9 || { echo 'Уже выполняется обновление' >&2; exit 1; }
# Read the line without buffering bytes belonging to docker save.
IFS= read -r payload
umask 077
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
printf '%s' "$payload" | base64 -d > "$work/compose.yaml"
# Preserve the actual configured PostgreSQL major version and project name,
# even if the operator changed the original compose.yaml on the target.
base=compose.yaml
if [[ -f compose.local-release.yaml ]]; then base=compose.local-release.yaml; fi
readarray -t settings < <(docker compose -f "$base" config --format json | python3 -c 'import json,sys; c=json.load(sys.stdin); print(c["name"]); print(c["services"]["db"]["image"]); print(c["services"]["frontend"]["ports"][0]["published"])')
[[ ${#settings[@]} -eq 3 ]]
project=${settings[0]}
db=${settings[1]}
port=${settings[2]}
[[ "$project" =~ ^[a-z0-9][a-z0-9_-]*$ && "$port" =~ ^[0-9]+$ ]]
gzip -dc | docker load
export OSPULSE_IMAGE_TAG="$tag" OSPULSE_POSTGRES_IMAGE="$db" OSPULSE_PORT="$port"
[[ "$(docker image inspect "ghcr.io/ogsvnv/ospulse-backend:$tag" --format '{{.Id}}')" == "$backend_id" ]]
[[ "$(docker image inspect "ghcr.io/ogsvnv/ospulse-frontend:$tag" --format '{{.Id}}')" == "$frontend_id" ]]
# Store a self-contained Compose file with exact image IDs encoded as local tags,
# and the existing DB image and port, without modifying original .env or compose.yaml.
python3 - "$work/compose.yaml" "$tag" "$db" "$port" <<'PY'
import sys
from pathlib import Path
p=Path(sys.argv[1])
s=p.read_text()
for old,new in (('${OSPULSE_IMAGE_TAG:-latest}',sys.argv[2]),('${OSPULSE_POSTGRES_IMAGE:-postgres:17-alpine}',sys.argv[3]),('${OSPULSE_PORT:-18080}',sys.argv[4])):
    if old not in s: raise SystemExit('Unexpected compose structure')
    s=s.replace(old,new)
p.write_text(s)
PY
# Validate and download PostgreSQL only when the image is not already cached.
compose=(docker compose --project-directory "$PWD" -p "$project" -f "$work/compose.yaml")
"${compose[@]}" config --quiet
if ! docker image inspect "$db" >/dev/null 2>&1; then "${compose[@]}" pull db; fi
"${compose[@]}" up -d --no-build --pull never --wait --wait-timeout 180
for component in backend frontend maintenance notifications website-checks; do
    id=$("${compose[@]}" ps -q "$component")
    [[ -n "$id" ]]
    expected=$backend_id
    [[ "$component" != frontend ]] || expected=$frontend_id
    [[ "$(docker inspect "$id" --format '{{.Image}}')" == "$expected" ]]
done
ready=false
for ((i=0;i<30;i++)); do
    # Authenticated API intentionally returns 401/403 without a session.
    code=$(curl -sS --max-time 3 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$port/api/hosts/" || true)
    if [[ "$code" == 401 || "$code" == 403 ]]; then ready=true; break; fi
    sleep 2
done
$ready || { echo 'API не готов; проверьте контейнеры, автоматический откат не выполняется' >&2; exit 1; }
install -m 600 "$work/compose.yaml" .compose.local-release.tmp
mv .compose.local-release.tmp compose.local-release.yaml
"${compose[@]}" ps
echo 'Для управления: docker compose -f compose.local-release.yaml ps'
