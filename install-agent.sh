#!/usr/bin/env bash
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin:/usr/local/bin
app=/opt/ospulse-agent
config=/etc/ospulse/agent.json
unit=ospulse-agent.service
repo=https://github.com/ogsvnv/ospulse.git
if [[ "${1:-}" == --help ]]; then
 echo "Usage: ospulse-agent [--install|--update|--configure|--check|--status|--logs|--restart|--uninstall]"
 exit 0
fi
[[ $EUID -eq 0 ]] || { echo 'Run via sudo bash or sudo ospulse-agent'; exit 1; }
(( $# <= 1 )) || exit 2
exec 8</dev/tty
exec 9>/run/lock/ospulse-agent.lock
flock -n 9 || { echo 'Another agent management operation is running'; exit 1; }
dialog=false
if command -v whiptail >/dev/null && [[ -n "${TERM:-}" && "$TERM" != dumb ]]; then dialog=true; fi
ask(){
 local prompt=$1 default=$2 value
 if $dialog; then whiptail --title 'OSPulse Agent' --inputbox "$prompt" 10 72 "$default" 3>&1 1>/dev/tty 2>&3 <&8
 else read -r -p "$prompt [$default]: " value <&8 || return 1; printf '%s' "${value:-$default}"; fi
}
secret(){
 local value
 if $dialog; then whiptail --title 'OSPulse Agent' --passwordbox "$1" 10 72 3>&1 1>/dev/tty 2>&3 <&8
 else read -r -s -p "$1: " value <&8 || return 1; echo >&2; printf '%s' "$value"; fi
}
confirm(){
 local answer
 if $dialog; then whiptail --title 'OSPulse Agent' --yesno "$1" 10 72 </dev/tty >/dev/tty
 else read -r -p "$1 [y/N]: " answer <&8; [[ "$answer" == y || "$answer" == Y ]]; fi
}
configure(){
 local url interval token default_url default_interval
 default_url=https://ospulse.relayfabric.tech
 default_interval=5
 if [[ -f "$config" ]]; then
  default_url=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["url"])' "$config")
  default_interval=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("interval",5))' "$config")
 fi
 url=$(ask "HTTPS-адрес сервера (узел: $(hostname))" "$default_url") || return 1
 interval=$(ask 'Интервал сбора, секунд (1–15)' "$default_interval") || return 1
 token=$(secret 'Токен узла (пусто — сохранить существующий)') || return 1
 # Secrets enter Python via stdin, not command-line arguments.
 printf '%s\n%s\n%s\n' "$url" "$interval" "$token" | "$app/venv/bin/python" -c '
import json,sys,os,tempfile,grp
from pathlib import Path
sys.path.insert(0,"/opt/ospulse-agent")
from ospulse_agent import validate_config
path=Path("/etc/ospulse/agent.json")
url,interval,token=sys.stdin.read().splitlines()
if not token and path.exists(): token=json.loads(path.read_text())["token"]
data=validate_config(dict(url=url,interval=int(interval),token=token))
fd,tmp=tempfile.mkstemp(dir=path.parent)
try:
    with os.fdopen(fd,"w") as f: json.dump(data,f); f.write("\n")
    os.chown(tmp,0,grp.getgrnam("ospulse").gr_gid)
    os.chmod(tmp,0o640)
    os.replace(tmp,path)
finally:
    if os.path.exists(tmp): os.unlink(tmp)
'
}
installed(){ [[ -f "$config" && -x "$app/venv/bin/python" ]]; }
install_agent(){
 local mode=$1 tmp
 if [[ "$mode" == update ]]; then installed || { echo 'Агент не установлен'; return 1; }
 else [[ ! -e "$config" ]] || { echo 'Агент уже настроен; используйте обновление'; return 1; }; fi
 apt-get update
 apt-get install -y python3 python3-venv git ca-certificates whiptail
 tmp=$(mktemp -d)
 (
 trap 'rm -rf -- "$tmp"' EXIT
 git clone --depth 1 "$repo" "$tmp/src"
 id ospulse >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin ospulse
 install -d -m 755 "$app"
 install -d -m 750 -o root -g ospulse /etc/ospulse
 python3 -m venv "$app/venv"
 "$app/venv/bin/pip" install -r "$tmp/src/agent/requirements.txt"
 install -m 644 "$tmp/src/agent/ospulse_agent.py" "$app/ospulse_agent.py"
 install -m 755 "$tmp/src/install-agent.sh" /usr/local/bin/ospulse-agent
 if [[ "$mode" == install ]]; then configure || exit 1; fi
 install -m 644 "$tmp/src/agent/ospulse-agent.service" "/etc/systemd/system/$unit"
 systemctl daemon-reload
 systemctl enable "$unit"
 systemctl restart "$unit"
 systemctl --no-pager status "$unit"
 )
}
check(){ installed && runuser -u ospulse -- "$app/venv/bin/python" "$app/ospulse_agent.py" --check; }
uninstall(){
 confirm 'Удалить агент, сервис и конфигурацию с этого компьютера?' || return 0
 if [[ -f "/etc/systemd/system/$unit" ]]; then
  systemctl disable --now "$unit"
  rm -f "/etc/systemd/system/$unit"
  systemctl daemon-reload
 fi
 rm -f "$config" /usr/local/bin/ospulse-agent
 rm -rf -- "$app"
 rmdir /etc/ospulse 2>/dev/null || true
 echo 'Агент удалён; история на сервере и системный пользователь сохранены.'
}
action(){
 case "$1" in
 --install) install_agent install ;;
 --update) install_agent update ;;
 --configure) installed && configure && systemctl restart "$unit" ;;
 --check) check ;;
 --status) systemctl --no-pager status "$unit" ;;
 --logs) journalctl -u "$unit" -n 100 --no-pager ;;
 --restart) systemctl restart "$unit" ;;
 --uninstall) uninstall ;;
 --modules) printf '%s\n' 'Активны: CPU, RAM, Swap, корневой диск, сеть, Uptime, Load Average.' 'Планируются: температура, SMART, Docker, systemd, SSH, обновления, удалённое управление.' ;;
 *) return 2 ;;
 esac
}
if [[ $# -gt 0 ]]; then action "$1"; exit; fi
if ! $dialog; then
 if confirm 'Установить whiptail для диалогового меню?'; then
  apt-get update; apt-get install -y whiptail
  if [[ -n "${TERM:-}" && "$TERM" != dumb ]]; then dialog=true; fi
 fi
fi
while true; do
 if $dialog; then
  choice=$(whiptail --title 'OSPulse Agent Installer' --menu "Узел: $(hostname)" 22 76 10 1 'Установить агент' 2 'Обновить агент' 3 'Изменить конфигурацию' 4 'Проверить подключение' 5 'Статус агента' 6 'Просмотр журнала' 7 'Перезапустить агент' 8 'Удалить агент' 9 'Модули мониторинга' 0 'Выход' 3>&1 1>/dev/tty 2>&3 <&8) || exit 0
 else
  printf '%s\n' '1 Установка | 2 Обновление | 3 Настройки | 4 Диагностика' '5 Статус | 6 Журнал | 7 Перезапуск | 8 Удаление | 9 Модули | 0 Выход'
  read -r -p 'Выбор: ' choice <&8 || exit 0
 fi
 case "$choice" in
  1) cmd=--install;; 2) cmd=--update;; 3) cmd=--configure;; 4) cmd=--check;; 5) cmd=--status;; 6) cmd=--logs;; 7) cmd=--restart;; 8) cmd=--uninstall;; 9) cmd=--modules;; 0) exit 0;; *) continue;;
 esac
 # Run the operation in a separate shell so errexit remains active.
 set +e
 (set -e; action "$cmd")
 status=$?
 set -e
 if ((status != 0)); then echo "Операция завершилась с кодом $status"; fi
 if [[ "$cmd" == --uninstall && ! -e "$config" ]]; then exit 0; fi
 read -r -p 'Enter — вернуться в меню' unused <&8 || exit 0
done
