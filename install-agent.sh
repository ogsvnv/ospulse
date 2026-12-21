#!/usr/bin/env bash
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin:/usr/local/bin
app=/opt/ospulse-agent
config=/etc/ospulse/agent.json
unit=ospulse-agent.service
repo=https://github.com/ogsvnv/ospulse.git
if [[ "${1:-}" == --version ]]; then
 if [[ -x "$app/venv/bin/python" && -f "$app/ospulse_agent.py" ]]; then
  exec "$app/venv/bin/python" "$app/ospulse_agent.py" --version
 fi
 echo "OSPulse Agent не установлен" >&2; exit 1
fi
if [[ "${1:-}" == --help ]]; then
 echo "Usage: ospulse-agent [--install|--update|--update-all|--enable-all-modules|--configure|--check|--status|--logs|--restart|--uninstall|--modules|--website-probe|--preview-menu|--version]"
 exit 0
fi
(( $# <= 1 )) || exit 2
preview=false
[[ "${1:-}" != --preview-menu ]] || preview=true
if ! $preview; then
 [[ $EUID -eq 0 ]] || { echo 'Run via sudo bash or sudo ospulse-agent'; exit 1; }
fi

# sudo use_pty may allocate a separate controlling terminal while stdin is
# a pipe. In this case keystrokes on the caller's terminal are not relayed.
# Do not attempt to bypass sudo's terminal policy or wait for inaccessible input.
if [[ -n "${SUDO_USER:-}" && ! -t 0 ]]; then
 echo 'Интерактивный запуск через curl | sudo bash не поддерживается: sudo может не передавать нажатия клавиш.' >&2
 echo 'Скачайте установщик и запустите его отдельной командой:' >&2
 echo 'curl -fsSL https://raw.githubusercontent.com/ogsvnv/ospulse/main/install-agent.sh -o ospulse-install-agent.sh && sudo bash ospulse-install-agent.sh' >&2
 exit 2
fi

# Read the script from its original stdin (possibly a pipe), but use one
# bidirectional controlling terminal for *all* interactive input/output.
if ! { exec 8<>/dev/tty; } 2>/dev/null; then
 echo 'Нет интерактивного терминала. Запустите установщик в терминале или через ssh -t.' >&2
 exit 1
fi
tty_state=$(stty -g <&8) || exit 1
restore_terminal(){ stty "$tty_state" <&8 2>/dev/null || true; }
trap restore_terminal EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

dialog=false
detect_dialog(){
 dialog=false
 if [[ "${OSPULSE_AGENT_TEXT:-0}" != 1 && -n "${TERM:-}" && "$TERM" != dumb ]] &&
    command -v whiptail >/dev/null && TERM="$TERM" tput cols >/dev/null 2>&1; then
  dialog=true
 fi
}
# Explicit output fd: whiptail writes its selected value to fd 3,
# while stdin, stdout and stderr all point to the actual terminal.
dialog_run(){ whiptail --output-fd 3 "$@" 3>&1 <&8 >&8 2>&8; }
detect_dialog
if ! $preview; then
 exec 9>/run/lock/ospulse-agent.lock
 flock -n 9 || { echo 'Another agent management operation is running'; exit 1; }
fi
ask(){
 local prompt=$1 default=$2 value
 if $dialog; then dialog_run --title 'OSPulse Agent' --inputbox "$prompt" 10 72 "$default"
 else printf '%s' "$prompt [$default]: " >&8; read -r value <&8 || return 1; printf '%s' "${value:-$default}"; fi
}
secret(){
 local value
 if $dialog; then dialog_run --title 'OSPulse Agent' --passwordbox "$1" 10 72
 else printf '%s' "$1: " >&8; read -r -s value <&8 || return 1; printf '\n' >&8; printf '%s' "$value"; fi
}
confirm(){
 local answer
 if $dialog; then dialog_run --title 'OSPulse Agent' --yesno "$1" 10 72
 else printf '%s' "$1 [y/N]: " >&8; read -r answer <&8; [[ "$answer" == y || "$answer" == Y ]]; fi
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
configure_website_probe(){
 installed || return 1
 local hosts current
 current=$("$app/venv/bin/python" "$app/website_client.py" --show-policy) || return 1
 hosts=$(ask 'public — публичные сайты из Web UI; домены через пробел — список; - — отключить' "$current") || return 1
 "$app/venv/bin/python" "$app/website_client.py" "$hosts"
}
configure_modules(){
 local docker=false units old_units temps=false ssh=false smart=false updates=false power=false
 old_units=$( "$app/venv/bin/python" -c 'from pathlib import Path; import sys; sys.path.insert(0,"/opt/ospulse-agent"); from monitor_modules import configuration; print(" ".join(configuration()[1]))' 2>/dev/null || true )
 if confirm 'Включить мониторинг Docker? Для сбора потребуется отдельно включить локальный root-таймер.'; then docker=true; fi
 units=$(ask 'Службы systemd через пробел (введите - для отключения)' "$old_units") || return 1
 # Use explicit "-" to clear an existing list in text mode.
 [[ "$units" != "-" ]] || units=''
 if confirm 'Включить мониторинг температур CPU и накопителей (чтение hwmon/sysfs, привилегии не расширяются)?'; then temps=true; fi
 if confirm 'Включить счётчик неудачных попыток входа SSH? Для сбора потребуется отдельно включить локальный root-таймер.'; then ssh=true; fi
 if confirm 'Включить SMART-диагностику накопителей? Требуется smartmontools (smartctl); сборщик отдельный root-таймер.'; then smart=true; fi
 if confirm 'Включить проверку доступных обновлений ОС (только счётчик, установка недоступна)?'; then updates=true; fi
 if confirm 'Включить мониторинг аккумулятора/ИБП (чтение /sys/class/power_supply, привилегии не расширяются)?'; then power=true; fi
 "$app/venv/bin/python" - "$docker" "$units" "$temps" "$ssh" "$smart" "$updates" "$power" <<'PYMODULE'
import json,sys,os,tempfile,grp
from pathlib import Path
sys.path.insert(0,"/opt/ospulse-agent")
from monitor_modules import UNIT,MAX_SERVICES
units=list(dict.fromkeys(sys.argv[2].split()))
if len(units)>MAX_SERVICES or any(not UNIT.fullmatch(u) for u in units):
    raise SystemExit("Некорректный список служб (до 16 имён *.service)")
path=Path("/etc/ospulse/modules.json")
fd,tmp=tempfile.mkstemp(dir=path.parent)
try:
    with os.fdopen(fd,"w") as f: json.dump({"docker":sys.argv[1]=="true","systemd":units,"temperatures":sys.argv[3]=="true","ssh":sys.argv[4]=="true","smart":sys.argv[5]=="true","updates":sys.argv[6]=="true","power":sys.argv[7]=="true"},f); f.write("\n")
    os.chown(tmp,0,grp.getgrnam("ospulse").gr_gid)
    os.chmod(tmp,0o640)
    os.replace(tmp,path)
finally:
    if os.path.exists(tmp): os.unlink(tmp)
PYMODULE
 if [[ "$docker" == true ]]; then
  echo 'Для активации Docker выполните отдельно: sudo systemctl enable --now ospulse-docker-snapshot.timer'
 else
  echo 'Если root-таймер ранее включался: sudo systemctl disable --now ospulse-docker-snapshot.timer'
 fi
 if [[ "$ssh" == true ]]; then
  echo 'Для активации счётчика SSH выполните отдельно: sudo systemctl enable --now ospulse-ssh-snapshot.timer'
 else
  echo 'Если root-таймер SSH ранее включался: sudo systemctl disable --now ospulse-ssh-snapshot.timer'
 fi
 if [[ "$smart" == true ]]; then
  echo 'Для активации SMART выполните отдельно: sudo systemctl enable --now ospulse-smart-snapshot.timer'
 else
  echo 'Если root-таймер SMART ранее включался: sudo systemctl disable --now ospulse-smart-snapshot.timer'
 fi
 echo 'Настройки модулей применяются автоматически.'
}
installed(){ [[ -f "$config" && -x "$app/venv/bin/python" ]]; }
install_agent(){
 local mode=$1 tmp version_tag version
 if [[ "$mode" != install ]]; then installed || { echo 'Агент не установлен'; return 1; }
 else [[ ! -e "$config" ]] || { echo 'Агент уже настроен; используйте обновление'; return 1; }; fi
 if ! command -v git >/dev/null; then
  apt-get update
  apt-get install -y git ca-certificates
 fi
 tmp=$(mktemp -d)
 (
 trap 'rm -rf -- "$tmp"' EXIT
 version_tag=$(git ls-remote --refs --tags "$repo" |
  awk '$2 ~ /^refs\/tags\/v[0-9][0-9]\.[0-9][0-9]\.[0-9][0-9]\.[1-9][0-9]*$/ {sub(/^refs\/tags\//,"",$2); print $2}' |
  sort -V | tail -n 1)
 if [[ -n "$version_tag" ]]; then
  version=${version_tag#v}
  git clone --depth 1 --branch "$version_tag" "$repo" "$tmp/src"
 else
  git clone --depth 1 --branch main "$repo" "$tmp/src"
  version=$(tr -d '\r\n' < "$tmp/src/VERSION")
 fi
 # The selected version tag pins both the agent source and its reported version.
 /bin/bash "$tmp/src/agent/apply-update.sh" "$mode" "$version"
 if [[ "$mode" == install ]]; then
  configure || exit 1
  systemctl daemon-reload
  systemctl enable "$unit"
  systemctl restart "$unit"
  systemctl --no-pager status "$unit"
 fi
 )
}
enable_all_modules(){
 installed || { echo 'Агент не установлен'; return 1; }
 "$app/venv/bin/python" "$app/module_admin.py" --enable-all
}
check(){ installed && runuser -u ospulse -- "$app/venv/bin/python" "$app/ospulse_agent.py" --check; }
uninstall(){
 confirm 'Удалить агент, сервис и конфигурацию с этого компьютера?' || return 0
 if [[ -f "/etc/systemd/system/$unit" ]]; then
  systemctl disable --now "$unit"
  if [[ -f /etc/systemd/system/ospulse-docker-snapshot.timer ]]; then
   systemctl disable --now ospulse-docker-snapshot.timer
   systemctl stop ospulse-docker-snapshot.service
   rm -f /etc/systemd/system/ospulse-docker-snapshot.timer /etc/systemd/system/ospulse-docker-snapshot.service
  fi
  if [[ -f /etc/systemd/system/ospulse-ssh-snapshot.timer ]]; then
   systemctl disable --now ospulse-ssh-snapshot.timer
   systemctl stop ospulse-ssh-snapshot.service
   rm -f /etc/systemd/system/ospulse-ssh-snapshot.timer /etc/systemd/system/ospulse-ssh-snapshot.service
  fi
  if [[ -f /etc/systemd/system/ospulse-smart-snapshot.timer ]]; then
   systemctl disable --now ospulse-smart-snapshot.timer
   systemctl stop ospulse-smart-snapshot.service
   rm -f /etc/systemd/system/ospulse-smart-snapshot.timer /etc/systemd/system/ospulse-smart-snapshot.service
  fi
  rm -f "/etc/systemd/system/$unit"
  systemctl daemon-reload
 fi
 rm -f "$config" /etc/ospulse/version /etc/ospulse/modules.json /etc/ospulse/website-probe.json /usr/local/bin/ospulse-agent
 rm -rf -- "$app"
 rmdir /etc/ospulse 2>/dev/null || true
 echo 'Агент удалён; история на сервере и системный пользователь сохранены.'
}
action(){
 case "$1" in
 --install) install_agent install ;;
 --update) install_agent update ;;
 --update-all) install_agent update-all ;;
 --enable-all-modules) enable_all_modules ;;
 --configure) installed && configure && systemctl restart "$unit" ;;
 --check) check ;;
 --status) systemctl --no-pager status "$unit" ;;
 --logs) journalctl -u "$unit" -n 100 --no-pager ;;
 --restart) systemctl restart "$unit" ;;
 --uninstall) uninstall ;;
 --website-probe) configure_website_probe ;;
 --modules) installed && configure_modules ;;
 *) return 2 ;;
 esac
}
choose_menu(){
 if $dialog; then
  dialog_run --title 'OSPulse Agent Installer' --menu "Узел: $(hostname)" 24 76 12 1 'Установить агент' 2 'Обновить агент' 3 'Изменить конфигурацию' 4 'Проверить подключение' 5 'Статус агента' 6 'Просмотр журнала' 7 'Перезапустить агент' 8 'Удалить агент' 9 'Модули мониторинга' 10 'Включить все модули' 11 'Обновить и включить все модули' 12 'Точка проверки сайтов' 0 'Выход'
 else
  printf '%s\n' '1 Установка | 2 Обновление | 3 Настройки | 4 Диагностика' '5 Статус | 6 Журнал | 7 Перезапуск | 8 Удаление | 9 Модули | 10 Включить все | 11 Обновить и включить все | 12 Точка проверки сайтов | 0 Выход' >&8
  printf 'Выбор: ' >&8
  local choice
  read -r choice <&8 || return 1
  printf '%s' "$choice"
 fi
}
# Non-mutating preview is useful for terminal diagnostics and PTY tests.
if $preview; then
 choice=$(choose_menu) || { echo 'MENU_CANCELLED'; exit 0; }
 printf 'MENU_SELECTION=%s\n' "$choice"
 exit 0
fi
if [[ $# -gt 0 ]]; then action "$1"; exit; fi
if ! $dialog && [[ "${OSPULSE_AGENT_TEXT:-0}" != 1 && "${TERM:-dumb}" != dumb ]] && ! command -v whiptail >/dev/null; then
 if confirm 'Установить whiptail для диалогового меню?'; then
  if apt-get update && apt-get install -y whiptail; then detect_dialog; fi
 fi
fi
while true; do
 choice=$(choose_menu) || exit 0
 case "$choice" in
  1) cmd=--install;; 2) cmd=--update;; 3) cmd=--configure;; 4) cmd=--check;; 5) cmd=--status;; 6) cmd=--logs;; 7) cmd=--restart;; 8) cmd=--uninstall;; 9) cmd=--modules;; 10) cmd=--enable-all-modules;; 11) cmd=--update-all;; 12) cmd=--website-probe;; 0) exit 0;; *) continue;;
 esac
 # Run the operation in a separate shell so errexit remains active.
 set +e
 (set -e; action "$cmd")
 status=$?
 set -e
 if ((status != 0)); then echo "Операция завершилась с кодом $status"; fi
 if [[ "$cmd" == --uninstall && ! -e "$config" ]]; then exit 0; fi
 printf 'Enter — вернуться в меню' >&8
 read -r unused <&8 || exit 0
done
