#!/usr/bin/env bash
# Called only by the local installer while its management lock is held.
# All installation rules belong to the fetched source revision.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin:/usr/local/bin
[[ $EUID -eq 0 ]] || exit 1
[[ $# -eq 2 ]] || exit 2
mode=$1
version=$2
case "$mode" in install|update|update-all) ;; *) exit 2;; esac
calver_pattern='^[0-9]{2}\.(0[1-9]|1[0-2])\.(0[1-9]|[12][0-9]|3[01])\.[1-9][0-9]*src=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
app=/opt/ospulse-agent
config=/etc/ospulse/agent.json
unit=ospulse-agent.service
if [[ "$mode" != install ]]; then
 [[ -f "$config" && -x "$app/venv/bin/python" ]] || { echo 'Агент не установлен'; exit 1; }
fi

# Check the complete bundle before touching installed Python files.
files=(website_probe.py website_client.py ospulse_agent.py monitor_modules.py docker_snapshot.py module_admin.py)
units=(ospulse-agent.service ospulse-docker-snapshot.service ospulse-docker-snapshot.timer)
for file in "${files[@]}" "${units[@]}" requirements.txt; do
 test -r "$src/agent/$file"
done
test -r "$src/install-agent.sh"
bash -n "$src/install-agent.sh"
apt-get update
apt-get install -y python3 python3-venv git ca-certificates whiptail curl
id ospulse >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin ospulse
install -d -o root -g root -m 755 "$app"
install -d -o root -g ospulse -m 750 /etc/ospulse
python3 -m venv "$app/venv"
"$app/venv/bin/pip" install -r "$src/agent/requirements.txt"
# Import from the new checkout, not previously installed modules.
(cd "$src/agent"; "$app/venv/bin/python" -B -c 'import ospulse_agent, monitor_modules, docker_snapshot, module_admin')
for file in "${files[@]}"; do
 install -o root -g root -m 644 "$src/agent/$file" "$app/$file"
done
version_tmp=$(mktemp /etc/ospulse/.version.XXXXXX)
trap 'rm -f -- "$version_tmp"' EXIT
printf '%s\\n' "$version" > "$version_tmp"
chown root:ospulse "$version_tmp"
chmod 640 "$version_tmp"
mv -fT -- "$version_tmp" /etc/ospulse/version
for file in "${units[@]}"; do
 install -o root -g root -m 644 "$src/agent/$file" "/etc/systemd/system/$file"
done
# Atomic replacement of the currently executing wrapper.
wrapper=$(mktemp /usr/local/bin/.ospulse-agent.XXXXXX)
trap 'rm -f -- "$wrapper"' EXIT
install -o root -g root -m 755 "$src/install-agent.sh" "$wrapper"
mv -fT -- "$wrapper" /usr/local/bin/ospulse-agent
if [[ "$mode" != install ]]; then
 systemctl daemon-reload
 systemctl enable "$unit"
 systemctl restart "$unit"
 systemctl is-active --quiet "$unit"
 if [[ "$mode" == update-all ]]; then
  "$app/venv/bin/python" "$app/module_admin.py" --enable-all
 fi
 systemctl --no-pager status "$unit"
fi

semver_pattern='^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?src=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
app=/opt/ospulse-agent
config=/etc/ospulse/agent.json
unit=ospulse-agent.service
if [[ "$mode" != install ]]; then
 [[ -f "$config" && -x "$app/venv/bin/python" ]] || { echo 'Агент не установлен'; exit 1; }
fi

# Check the complete bundle before touching installed Python files.
files=(website_probe.py website_client.py ospulse_agent.py monitor_modules.py docker_snapshot.py module_admin.py)
units=(ospulse-agent.service ospulse-docker-snapshot.service ospulse-docker-snapshot.timer)
for file in "${files[@]}" "${units[@]}" requirements.txt; do
 test -r "$src/agent/$file"
done
test -r "$src/install-agent.sh"
bash -n "$src/install-agent.sh"
apt-get update
apt-get install -y python3 python3-venv git ca-certificates whiptail curl
id ospulse >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin ospulse
install -d -o root -g root -m 755 "$app"
install -d -o root -g ospulse -m 750 /etc/ospulse
python3 -m venv "$app/venv"
"$app/venv/bin/pip" install -r "$src/agent/requirements.txt"
# Import from the new checkout, not previously installed modules.
(cd "$src/agent"; "$app/venv/bin/python" -B -c 'import ospulse_agent, monitor_modules, docker_snapshot, module_admin')
for file in "${files[@]}"; do
 install -o root -g root -m 644 "$src/agent/$file" "$app/$file"
done
for file in "${units[@]}"; do
 install -o root -g root -m 644 "$src/agent/$file" "/etc/systemd/system/$file"
done
# Atomic replacement of the currently executing wrapper.
wrapper=$(mktemp /usr/local/bin/.ospulse-agent.XXXXXX)
trap 'rm -f -- "$wrapper"' EXIT
install -o root -g root -m 755 "$src/install-agent.sh" "$wrapper"
mv -fT -- "$wrapper" /usr/local/bin/ospulse-agent
if [[ "$mode" != install ]]; then
 systemctl daemon-reload
 systemctl enable "$unit"
 systemctl restart "$unit"
 systemctl is-active --quiet "$unit"
 if [[ "$mode" == update-all ]]; then
  "$app/venv/bin/python" "$app/module_admin.py" --enable-all
 fi
 systemctl --no-pager status "$unit"
fi

[[ "$version" =~ $calver_pattern || "$version" =~ $semver_pattern ]] || {
 echo 'Некорректная версия агента' >&2
 exit 2
}
src=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
app=/opt/ospulse-agent
config=/etc/ospulse/agent.json
unit=ospulse-agent.service
if [[ "$mode" != install ]]; then
 [[ -f "$config" && -x "$app/venv/bin/python" ]] || { echo 'Агент не установлен'; exit 1; }
fi

# Check the complete bundle before touching installed Python files.
files=(website_probe.py website_client.py ospulse_agent.py monitor_modules.py docker_snapshot.py module_admin.py)
units=(ospulse-agent.service ospulse-docker-snapshot.service ospulse-docker-snapshot.timer)
for file in "${files[@]}" "${units[@]}" requirements.txt; do
 test -r "$src/agent/$file"
done
test -r "$src/install-agent.sh"
bash -n "$src/install-agent.sh"
apt-get update
apt-get install -y python3 python3-venv git ca-certificates whiptail curl
id ospulse >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin ospulse
install -d -o root -g root -m 755 "$app"
install -d -o root -g ospulse -m 750 /etc/ospulse
python3 -m venv "$app/venv"
"$app/venv/bin/pip" install -r "$src/agent/requirements.txt"
# Import from the new checkout, not previously installed modules.
(cd "$src/agent"; "$app/venv/bin/python" -B -c 'import ospulse_agent, monitor_modules, docker_snapshot, module_admin')
for file in "${files[@]}"; do
 install -o root -g root -m 644 "$src/agent/$file" "$app/$file"
done
for file in "${units[@]}"; do
 install -o root -g root -m 644 "$src/agent/$file" "/etc/systemd/system/$file"
done
# Atomic replacement of the currently executing wrapper.
wrapper=$(mktemp /usr/local/bin/.ospulse-agent.XXXXXX)
trap 'rm -f -- "$wrapper"' EXIT
install -o root -g root -m 755 "$src/install-agent.sh" "$wrapper"
mv -fT -- "$wrapper" /usr/local/bin/ospulse-agent
if [[ "$mode" != install ]]; then
 systemctl daemon-reload
 systemctl enable "$unit"
 systemctl restart "$unit"
 systemctl is-active --quiet "$unit"
 if [[ "$mode" == update-all ]]; then
  "$app/venv/bin/python" "$app/module_admin.py" --enable-all
 fi
 systemctl --no-pager status "$unit"
fi
