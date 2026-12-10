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
  --build-only     сборка и проверки без SSH, тегов и изменения сервера
  --host HOST      сервер развёртывания (по умолчанию park)
Локальная рабочая копия должна быть чистой. Переключение веток не требуется.
Версия деплоя рассчитывается по CalVer YY.MM.DD.N и Git-тегам origin.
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
for cmd in git docker flock mktemp tar gzip ssh base64 python3 awk; do command -v "$cmd" >/dev/null; done
exec 9>"$(git rev-parse --absolute-git-dir)/local-deploy.lock"
flock -n 9 || { echo 'Локальная сборка уже выполняется' >&2; exit 1; }
git check-ref-format "refs/heads/$branch" >/dev/null || { echo 'Недопустимое имя ветки' >&2; exit 2; }
[[ -z "$(git status --porcelain)" ]] || { echo 'Рабочая копия должна быть чистой; сохраните изменения перед сборкой' >&2; exit 1; }
git fetch --no-tags origin "refs/heads/$branch:refs/remotes/origin/$branch"
sha=$(git rev-parse --verify "refs/remotes/origin/$branch^{commit}")
[[ "$sha" =~ ^[a-f0-9]{40}$ ]]
echo "Источник: origin/$branch ($sha)"
if [[ "$branch" != main ]] && ! $build_only; then
    echo "ВНИМАНИЕ: тестовая ветка $branch будет развёрнута на $host вместо работающей версии."
    echo 'Убедитесь, что резервная копия БД создана. Автоматического отката миграций нет.'
fi
version_date=${OSPULSE_CALVER_DATE:-$(date +%y.%m.%d)}
work=$(mktemp -d)
pids=()
reserved=false
keep_reservation=false
published=false
reservation_ref=''
cleanup(){
    local code=$?
    trap - EXIT
    if $reserved && ! $keep_reservation; then
        if ! git push origin ":$reservation_ref" >/dev/null 2>&1; then
            echo "Не удалось удалить временный тег $reservation_ref; удалите его вручную." >&2
        fi
    fi
    for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done
    for pid in "${pids[@]}"; do wait "$pid" 2>/dev/null || true; done
    rm -rf -- "$work"
    exit "$code"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

candidate_version(){
    git ls-remote --refs --tags origin | awk '{print $2}' |
        python3 "$PWD/scripts/calcver.py" --date "$version_date"
}
reserve_version(){
    local attempt candidate_ref remote_ref
    for attempt in 1 2 3 4 5; do
        version=$(candidate_version)
        candidate_ref="refs/tags/deploy-reservation-$version"
        if git push origin "$sha:$candidate_ref" >/dev/null 2>&1; then
            reservation_ref=$candidate_ref
            reserved=true
            return 0
        fi
        remote_ref=$(git ls-remote --refs origin "$candidate_ref" | awk 'NR == 1 {print $2}')
        if [[ "$remote_ref" == "$candidate_ref" ]]; then
            continue
        fi
        echo 'Не удалось зарезервировать CalVer-тег в origin; проверьте push-доступ.' >&2
        return 1
    done
    echo 'Не удалось выделить уникальный CalVer номер после пяти попыток.' >&2
    return 1
}
if $build_only; then
    version=$(candidate_version)
else
    remote_arch=$(ssh -o BatchMode=yes "$host" 'uname -m')
    arch=$(docker info --format '{{.Architecture}}')
    case "$arch:$remote_arch" in x86_64:x86_64|amd64:x86_64|aarch64:aarch64|arm64:aarch64) ;; *) echo "Несовместимые архитектуры: $arch / $remote_arch" >&2; exit 1;; esac
    ssh -o BatchMode=yes "$host" 'cd ~/ospulse && test -f .env && test -f compose.yaml && docker compose version >/dev/null && command -v flock >/dev/null && command -v python3 >/dev/null && command -v curl >/dev/null'
    reserve_version
fi
[[ "$version" =~ ^[0-9]{2}\\.(0[1-9]|1[0-2])\\.(0[1-9]|[12][0-9]|3[01])\\.[1-9][0-9]*$ ]] || {
    echo "Калькулятор вернул недопустимую версию: $version" >&2
    exit 1
}
tag="local-$version"
backend="ghcr.io/ogsvnv/ospulse-backend:$tag"
frontend="ghcr.io/ogsvnv/ospulse-frontend:$tag"
git archive "$sha" | tar -x -C "$work"
stage='parallel build'
build_component(){
    local component=$1 image=$2
    local context="$work/$component"
    local args=(--build-arg "OSPULSE_VERSION=$version")
    if [[ "$component" == frontend ]]; then
        context="$work"
        args+=(-f "$work/frontend/Dockerfile" --build-arg "OSPULSE_BUILD_REVISION=$sha")
    fi
    docker build "${args[@]}" --label "org.opencontainers.image.source=https://github.com/ogsvnv/ospulse" --label "org.opencontainers.image.revision=$sha" --label "org.opencontainers.image.version=$version" -t "$image" "$context" 2>&1 | sed -u "s/^/[$component] /"
}
echo "Параллельная сборка backend и frontend ($sha, $version)"
build_component backend "$backend" & pids+=("$!")
build_component frontend "$frontend" & pids+=("$!")
failed=0
for pid in "${pids[@]}"; do wait "$pid" || failed=1; done
pids=()
((failed == 0)) || { echo 'Сборка не прошла; сервер не изменён' >&2; exit 1; }
stage='tests'
docker run --rm -e DJANGO_SECRET_KEY=local-ci-only -e SECURE_COOKIES=0 "$backend" python manage.py test monitor
bash -n "$work/install-server.sh" "$work/install-agent.sh" "$work/agent/apply-update.sh" "$work/scripts/install-local-release.sh"
for image in "$backend" "$frontend"; do
    [[ "$(docker image inspect "$image" --format '{{index .Config.Labels "org.opencontainers.image.revision"}}')" == "$sha" ]]
    [[ "$(docker image inspect "$image" --format '{{index .Config.Labels "org.opencontainers.image.version"}}')" == "$version" ]]
done
backend_id=$(docker image inspect "$backend" --format '{{.Id}}')
frontend_id=$(docker image inspect "$frontend" --format '{{.Id}}')
echo "Локальные проверки пройдены: $version ($tag)"
if $build_only; then
    echo 'Режим build-only: версия показана как кандидат; Git-теги не создавались.'
    exit 0
fi
stage='transfer and deployment'
payload=$(base64 -w0 "$work/compose.yaml")
remote_script=$(base64 -w0 "$work/scripts/install-local-release.sh")
{ printf '%s\\n' "$payload"; docker save "$backend" "$frontend" | gzip -1; } |
ssh -o BatchMode=yes "$host" "bash -c \\"\\$(printf %s '$remote_script' | base64 -d)\\" -- '$tag' '$version' '$backend_id' '$frontend_id'"
stage='publish version tag'
for attempt in 1 2 3; do
    if git push origin "$sha:refs/tags/v$version" >/dev/null 2>&1; then
        published=true
        break
    fi
    existing_sha=$(git ls-remote --refs origin "refs/tags/v$version" | awk 'NR == 1 {print $1}')
    if [[ "$existing_sha" == "$sha" ]]; then
        published=true
        break
    fi
    sleep 1
done
if ! $published; then
    keep_reservation=true
    echo "Сервер обновлён, но Git-тег v$version не опубликован. Временный тег $reservation_ref сохранён для восстановления." >&2
    exit 1
fi
if git push origin ":$reservation_ref" >/dev/null 2>&1; then
    reserved=false
else
    echo "Версия опубликована, но временный тег $reservation_ref не удалён." >&2
fi
printf '✅ OSPulse %s (%s, %s) установлен на %s. Время: %d сек.\\n' "$version" "$branch" "$sha" "$host" "$((SECONDS-start))"
