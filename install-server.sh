#!/usr/bin/env bash
set -euo pipefail
dir="${OSPULSE_DIR:-$HOME/ospulse}"
command -v git >/dev/null && command -v docker >/dev/null && docker compose version >/dev/null || { echo 'Install Git, Docker and Compose first'; exit 1; }
case "${1:-}" in
 --update) test -d "$dir/.git"; git -C "$dir" pull --ff-only ;;
 "") test ! -e "$dir" || { echo 'Directory exists; use --update'; exit 1; }; git clone https://github.com/ogsvnv/ospulse.git "$dir" ;;
 *) echo 'Usage: install-server.sh [--update]'; exit 1 ;;
esac
cd "$dir"
if [[ ! -f .env ]]; then
 umask 077
 read -r -p 'Public hostname (e.g. ospulse.example.com): ' host </dev/tty
 [[ "$host" =~ ^[a-zA-Z0-9.-]+$ ]] || exit 1
 printf 'DJANGO_SECRET_KEY=%s\nPOSTGRES_PASSWORD=%s\nALLOWED_HOSTS=localhost,127.0.0.1,%s\nCSRF_TRUSTED_ORIGINS=https://%s\nSECURE_COOKIES=1\nOSPULSE_PORT=18080\n' "$(openssl rand -hex 32)" "$(openssl rand -hex 32)" "$host" "$host" > .env
fi
docker compose pull
docker compose up -d --no-build --pull never
port=$(sed -n 's/^OSPULSE_PORT=//p' .env | tail -n 1)
echo "Configure HTTPS reverse proxy to 127.0.0.1:${OSPULSE_PORT:-${port:-18080}}, then run:"
echo "cd $dir && docker compose exec backend python manage.py createsuperuser"
