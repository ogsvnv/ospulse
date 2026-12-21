"""Local privileged configuration helper; never called by the monitoring server."""
import argparse
import grp
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from monitor_modules import CONFIG, MAX_SERVICES, UNIT, configuration
from website_client import ensure_default_policy

PRIORITY = (
    "ospulse-agent.service", "docker.service", "containerd.service",
    "nginx.service", "apache2.service", "caddy.service", "ssh.service",
    "sshd.service", "postgresql.service", "redis-server.service",
    "zabbix-agent2.service", "zabbix-server.service", "x-ui.service",
    "osgate.service", "cron.service", "tailscaled.service",
)


def select_services(existing, available):
    units = list(dict.fromkeys(existing))
    available = {u for u in available if isinstance(u, str) and UNIT.fullmatch(u)}
    for unit in (*PRIORITY, *sorted(available)):
        if unit in available and unit not in units and len(units) < MAX_SERVICES:
            units.append(unit)
    return units or ["ospulse-agent.service"]


def discover_services():
    proc = subprocess.run(
        ["/usr/bin/systemctl", "list-units", "--type=service",
         "--state=running,failed", "--no-legend", "--plain", "--no-pager"],
        check=True, capture_output=True, text=True, timeout=15,
    )
    return [line.split()[0] for line in proc.stdout.splitlines() if line.split()]


def sensors_present():
    for base, pattern in ((Path("/sys/class/hwmon"), "hwmon*"), (Path("/sys/class/thermal"), "thermal_zone*")):
        try:
            if any(base.glob(pattern)):
                return True
        except OSError:
            pass
    return False


def write_config(path, units, gid, temperatures=True, ssh=True, smart=True, updates=True, power=True):
    fd, tmp = tempfile.mkstemp(prefix=".modules-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump({"docker": True, "systemd": units, "temperatures": temperatures, "ssh": ssh, "smart": smart, "updates": updates, "power": power}, stream, indent=2)
            stream.write("\n")
        os.chown(tmp, 0, gid)
        os.chmod(tmp, 0o640)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def enable_all():
    _, existing, _, _, _, _, _ = configuration()
    units = select_services(existing, discover_services())
    temperatures = sensors_present()
    write_config(CONFIG, units, grp.getgrnam("ospulse").gr_gid, temperatures, True, True, True, True)
    print("systemd: " + ", ".join(units), flush=True)
    print("Температуры: " + ("модуль включён" if temperatures else "сенсоры не обнаружены, модуль отключён"), flush=True)
    if os.access("/usr/bin/docker", os.X_OK):
        subprocess.run(["/usr/bin/systemctl", "enable", "--now",
                        "ospulse-docker-snapshot.timer"], check=True, timeout=60)
        subprocess.run(["/usr/bin/systemctl", "is-active", "--quiet",
                        "ospulse-docker-snapshot.timer"], check=True, timeout=15)
        print("Docker: сборщик включён")
    else:
        print("Docker: модуль включён, Docker Engine не обнаружен")
    subprocess.run(["/usr/bin/systemctl", "enable", "--now",
                    "ospulse-ssh-snapshot.timer"], check=True, timeout=60)
    print("SSH: сборщик счётчика неудачных попыток включён")
    if shutil.which("smartctl") or os.access("/usr/sbin/smartctl", os.X_OK):
        subprocess.run(["/usr/bin/systemctl", "enable", "--now",
                        "ospulse-smart-snapshot.timer"], check=True, timeout=60)
        print("SMART: сборщик включён")
    else:
        print("SMART: модуль включён, smartctl не обнаружен (установите smartmontools)")
    print("Обновления ОС: модуль включён (только проверка и счётчик, установка недоступна)")
    print("Аккумулятор/ИБП: модуль включён (чтение /sys/class/power_supply, привилегии не расширяются)")
    mode = ensure_default_policy(grp.getgrnam("ospulse").gr_gid)
    print("Проверка сайтов: " + mode)
    if mode == "invalid":
        raise ValueError("Invalid local website policy")
    print("Все поддерживаемые дополнительные модули настроены (локальные запреты сохранены).")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--enable-all", action="store_true", required=True)
    parser.parse_args()
    if os.geteuid() != 0:
        raise SystemExit("Требуются права root")
    try:
        enable_all()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        raise SystemExit("Не удалось полностью настроить модули; проверьте локальную конфигурацию и systemd")
