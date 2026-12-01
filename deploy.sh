#!/usr/bin/env bash
set -Eeuo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
start=$SECONDS
stage='preflight'
trap 'echo "Ошибка на этапе: $stage. Автоматический откат БД не выполняется." >&2' ERR
usage(){
    cat <<EOF
Использование: $0 [--branch BRANCH] [--build-only] [--host HOST]
  --branch BRANCH  собрать актуальный коммит origin/BRANCH (по умолчанию main)
  --build-only     сборка и проверки без SSH и изменения сервера
  --host HOST      сервер развёртывания (по умолчанию park)
Локальная рабочая копия должна быть чистой. Переключение веток не требуется.
EOF
}
host=park
branch=main
build_only=false
while (($#)); do
    case "$1" in
      --build-only) build_only=true; shift ;;
      --branch) [[ $# -ge 2 && -n "$2" && "$2" != -* ]] || { usage >&2; exit 2; }; branch=$2; shift 2 ;;
      --host) [[ $# -ge 2 && "$2" =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]*$ ]] || exit 2; host=$2; shift 2 ;;
      -h|--help) usage; exit 0 ;;
      *) usage >&2; exit 2 ;;
    esac
done
for cmd in git docker flock mktemp tar gzip ssh base64; do command -v "$cmd" >/dev/null; done
exec 9>"$(git rev-parse --absolute-git-dir)/local-deploy.lock"
flock -n 9 || { echo 'Локальная сборка уже выполняется' >&2; exit 1; }
git check-ref-format "refs/heads/$branch" >/dev/null || { echo 'Недопустимое имя ветки' >&2; exit 2; }
[[ -z "$(git status --porcelain)" ]] || { echo 'Рабочая копия должна быть чистой; сохраните изменения перед сборкой' >&2; exit 1; }
# Fetch the exact branch, not an ambiguous tag or a user-supplied refspec.
# Pin its commit before building; neither checkout nor local branch is changed.
git fetch --no-tags origin "refs/heads/$branch:refs/remotes/origin/$branch"
sha=$(git rev-parse --verify "refs/remotes/origin/$branch^{commit}")
[[ "$sha" =~ ^[a-f0-9]{40}$ ]]
echo "Источник: origin/$branch ($sha)"
if [[ "$branch" != main ]] && ! $build_only; then
    echo "ВНИМАНИЕ: тестовая ветка $branch будет развёрнута на $host вместо работающей версии."
    echo 'Убедитесь, что резервная копия БД создана. Автоматического отката миграций нет.'
fi
tag="local-sha-$sha"
backend="ghcr.io/ogsvnv/ospulse-backend:$tag"
frontend="ghcr.io/ogsvnv/ospulse-frontend:$tag"
arch=$(docker info --format '{{.Architecture}}')
if ! $build_only; then
    remote_arch=$(ssh -o BatchMode=yes "$host" 'uname -m')
    case "$arch:$remote_arch" in x86_64:x86_64|amd64:x86_64|aarch64:aarch64|arm64:aarch64) ;; *) echo "Несовместимые архитектуры: $arch / $remote_arch" >&2; exit 1;; esac
    ssh -o BatchMode=yes "$host" 'cd ~/ospulse && test -f .env && test -f compose.yaml && docker compose version >/dev/null && command -v flock >/dev/null && command -v python3 >/dev/null && command -v curl >/dev/null'
fi
work=$(mktemp -d)
pids=()
cleanup(){
    local code=$?
    trap - EXIT
    for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done
    for pid in "${pids[@]}"; do wait "$pid" 2>/dev/null || true; done
    rm -rf -- "$work"
    exit "$code"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
git archive "$sha" | tar -x -C "$work"
stage='parallel build'
build_component(){
    local component=$1 image=$2
    local context="$work/$component"
    local args=()
    if [[ "$component" == frontend ]]; then
        context="$work"
        args=(-f "$work/frontend/Dockerfile" --build-arg "OSPULSE_BUILD_REVISION=$sha")
    fi
    docker build "${args[@]}" --label "org.opencontainers.image.source=https://github.com/ogsvnv/ospulse" --label "org.opencontainers.image.revision=$sha" -t "$image" "$context" 2>&1 | sed -u "s/^/[$component] /"
}
echo "Параллельная сборка backend и frontend ($sha)"
build_component backend "$backend" & pids+=("$!")
build_component frontend "$frontend" & pids+=("$!")
failed=0
for pid in "${pids[@]}"; do wait "$pid" || failed=1; done
pids=()
((failed == 0)) || { echo 'Сборка не прошла; сервер не изменён' >&2; exit 1; }
stage='tests'
docker run --rm -e DJANGO_SECRET_KEY=local-ci-only -e SECURE_COOKIES=0 "$backend" python manage.py test monitor
bash -n "$work/install-server.sh" "$work/install-agent.sh"
for image in "$backend" "$frontend"; do
    [[ "$(docker image inspect "$image" --format '{{index .Config.Labels "org.opencontainers.image.revision"}}')" == "$sha" ]]
done
backend_id=$(docker image inspect "$backend" --format '{{.Id}}')
frontend_id=$(docker image inspect "$frontend" --format '{{.Id}}')
echo "Локальные проверки пройдены: $tag"
if $build_only; then exit 0; fi
stage='transfer and deployment'
# One SSH session owns the deployment lock from image transfer through verification.
# First line is a base64 source Compose file, remaining input is the image tar stream.
payload=$(base64 -w0 "$work/compose.yaml")
remote_script=$(base64 -w0 "$work/scripts/install-local-release.sh")
{ printf '%s\n' "$payload"; docker save "$backend" "$frontend" | gzip -1; } |
ssh -o BatchMode=yes "$host" "bash -c \"\$(printf %s '$remote_script' | base64 -d)\" -- '$tag' '$backend_id' '$frontend_id'"
printf '✅ OSPulse %s (%s) установлен на %s. Время: %d сек.\n' "$tag" "$branch" "$host" "$((SECONDS-start))"
