#!/usr/bin/env bash
set -euo pipefail
if [[ $EUID -ne 0 ]]; then echo 'Run via sudo bash'; exit 1; fi
case "${1:-}" in ""|--update) ;; *) exit 1;; esac
if [[ "${1:-}" == --update ]]; then test -f /etc/ospulse/agent.json; else test ! -e /etc/ospulse/agent.json || { echo 'Already configured; use --update'; exit 1; }; fi
apt-get update
apt-get install -y python3 python3-venv git ca-certificates
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
git clone --depth 1 https://github.com/ogsvnv/ospulse.git "$tmp/src"
id ospulse >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin ospulse
install -d -m 755 /opt/ospulse-agent
install -d -m 750 -o root -g ospulse /etc/ospulse
install -m 644 "$tmp/src/agent/ospulse_agent.py" /opt/ospulse-agent/
python3 -m venv /opt/ospulse-agent/venv
/opt/ospulse-agent/venv/bin/pip install -r "$tmp/src/agent/requirements.txt"
if [[ ! -f /etc/ospulse/agent.json ]]; then
 read -r -p 'OSPulse HTTPS URL: ' url </dev/tty
 [[ "$url" == https://* ]] || exit 1
 read -r -s -p 'Host token: ' token </dev/tty; echo
 [[ -n "$token" ]] || exit 1
 umask 077
 printf '%s\n%s\n' "$url" "$token" | python3 -c 'import json,sys; print(json.dumps(dict(zip(("url","token"),sys.stdin.read().splitlines()))))' > /etc/ospulse/agent.json
 chown root:ospulse /etc/ospulse/agent.json
 chmod 640 /etc/ospulse/agent.json
fi
install -m 644 "$tmp/src/agent/ospulse-agent.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable ospulse-agent
systemctl restart ospulse-agent
systemctl --no-pager status ospulse-agent
