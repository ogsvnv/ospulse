#!/usr/bin/env bash
set -Eeuo pipefail
cd ~/ospulse
test -f .env
test -f compose.yaml
tag=$1
version=$2
backend_id=$3
frontend_id=$4
[[ "$version" =~ ^[0-9]{2}\\.(0[1-9]|1[0-2])\\.(0[1-9]|[12][0-9]|3[01])\\.[1-9][0-9]*$ ]]
[[ "$tag" == "local-$version" ]]
[[ "$backend_id" =~ ^sha256:[a-f0-9]{64}$ && "$frontend_id" =~ ^sha256:[a-f0-9]{64}$ ]]
exec 9>.deploy.lock
flock -n 9 || { echo 'Уже выполняется обновление' >&2; exit 1; }
IFS= read -r payload
umask 077
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
printf '%s' "$payload" | base64 -d > "$work/compose.yaml"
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
for pair in "backend:$backend_id" "frontend:$frontend_id"; do
    component=${pair%%:*}
    expected_id=${pair#*:}
    image="ghcr.io/ogsvnv/ospulse-$component:$tag"
    [[ "$(docker image inspect "$image" --format '{{.Id}}')" == "$expected_id" ]]
    [[ "$(docker image inspect "$image" --format '{{index .Config.Labels "org.opencontainers.image.version"}}')" == "$version" ]]
done
python3 - "$work/compose.yaml" "$tag" "$db" "$port" <<'PY'
import sys
from pathlib import Path

path = Path(sys.argv[1])
content = path.read_text()
for old, new in (
    ('${OSPULSE_IMAGE_TAG:-latest}', sys.argv[2]),
    ('${OSPULSE_POSTGRES_IMAGE:-postgres:17-alpine}', sys.argv[3]),
    ('${OSPULSE_PORT:-18080}', sys.argv[4]),
):
    if old not in content:
        raise SystemExit('Unexpected compose structure')
    content = content.replace(old, new)
path.write_text(content)
PY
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
    code=$(curl -sS --max-time 3 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$port/api/hosts/" || true)
    if [[ "$code" == 401 || "$code" == 403 ]]; then ready=true; break; fi
    sleep 2
done
$ready || { echo 'API не готов; проверьте контейнеры, автоматический откат не выполняется' >&2; exit 1; }
install -m 600 "$work/compose.yaml" .compose.local-release.tmp
mv .compose.local-release.tmp compose.local-release.yaml
"${compose[@]}" ps
echo 'Для управления: docker compose -f compose.local-release.yaml ps'
