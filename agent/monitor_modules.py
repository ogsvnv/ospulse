"""Local, opt-in monitoring modules. Never execute commands supplied by the server."""
import json
import re
import subprocess
import threading
import time
from pathlib import Path

import update_check

CONFIG = Path('/etc/ospulse/modules.json')
DOCKER_SNAPSHOT = Path('/run/ospulse-docker/snapshot.json')
SSH_SNAPSHOT = Path('/run/ospulse-ssh/snapshot.json')
SMART_SNAPSHOT = Path('/run/ospulse-smart/snapshot.json')
HWMON = Path('/sys/class/hwmon')
THERMAL = Path('/sys/class/thermal')
POWER_SUPPLY = Path('/sys/class/power_supply')
UNIT = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.@:\\-]{0,119}\.service')
MAX_SERVICES = 16
MAX_CONTAINERS = 256
MAX_SENSORS = 32
MAX_DISKS = 16
MAX_POWER_DEVICES = 8
MODULES = ('docker', 'systemd', 'temperatures', 'ssh', 'smart', 'updates', 'power')
PERIOD = 30


def result(status, rows=None, reason=''):
    return {'status': status, 'rows': rows if rows is not None else [], 'reason': reason,
            'collected_at': int(time.time())}


def read_json(path, limit):
    with path.open('rb') as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError('File too large')
    return json.loads(raw)


def configuration(path=CONFIG):
    try:
        data = read_json(path, 8192)
    except FileNotFoundError:
        data = {}
    if not isinstance(data, dict) or set(data) - set(MODULES):
        raise ValueError('Invalid module config')
    docker = data.get('docker', False)
    units = data.get('systemd', [])
    temperatures = data.get('temperatures', False)
    ssh = data.get('ssh', False)
    smart = data.get('smart', False)
    updates = data.get('updates', False)
    power = data.get('power', False)
    if type(docker) is not bool or not isinstance(units, list) or len(units) > MAX_SERVICES \
            or type(temperatures) is not bool or type(ssh) is not bool or type(smart) is not bool \
            or type(updates) is not bool or type(power) is not bool:
        raise ValueError('Invalid module config')
    if any(not isinstance(unit, str) or not UNIT.fullmatch(unit) for unit in units):
        raise ValueError('Invalid service name')
    return docker, list(dict.fromkeys(units)), temperatures, ssh, smart, updates, power


def text(value, limit=128):
    return ''.join(c for c in str(value) if 32 <= ord(c) != 127)[:limit]


def service_metrics(units):
    if not units:
        return result('disabled')
    rows = []
    for unit in units:
        try:
            completed = subprocess.run(
                ['/usr/bin/systemctl', '--no-pager', '--property=LoadState,ActiveState,SubState,NRestarts',
                 'show', '--', unit], capture_output=True, text=True, timeout=2, check=False)
            values = dict(line.split('=', 1) for line in completed.stdout.splitlines() if '=' in line)
            if completed.returncode and not values.get('LoadState'):
                rows.append({'name': unit, 'load': 'unknown', 'active': 'unknown', 'sub': 'unknown', 'restarts': None})
                continue
            restarts = values.get('NRestarts', '')
            rows.append({'name': unit, 'load': text(values.get('LoadState', 'unknown')),
                         'active': text(values.get('ActiveState', 'unknown')),
                         'sub': text(values.get('SubState', 'unknown')),
                         'restarts': int(restarts) if restarts.isascii() and restarts.isdigit() and len(restarts) <= 15 else None})
        except (OSError, subprocess.SubprocessError, ValueError):
            rows.append({'name': unit, 'load': 'unknown', 'active': 'unknown', 'sub': 'unknown', 'restarts': None})
    if all(row['load'] == 'unknown' for row in rows):
        return result('unavailable', rows, 'systemctl_unavailable')
    return result('ok', rows)


def docker_metrics(enabled, path=DOCKER_SNAPSHOT):
    if not enabled:
        return result('disabled')
    try:
        data = read_json(path, 262144)
        if not isinstance(data, dict) or type(data.get('collected_at')) is not int:
            raise ValueError
        age = time.time() - data['collected_at']
        if age < -10 or age > 120:
            return result('unavailable', reason='snapshot_stale')
        if data.get('status') != 'ok':
            return result('unavailable', reason='collector_unavailable')
        rows = data.get('rows')
        if not isinstance(rows, list) or len(rows) > MAX_CONTAINERS:
            raise ValueError
        clean = []
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError
            item = {key: text(row.get(key, ''), 256 if key == 'image' else 128)
                    for key in ('id', 'name', 'image', 'state', 'health', 'started_at')}
            restarts = row.get('restarts')
            item['restarts'] = restarts if type(restarts) is int and 0 <= restarts <= 10**15 else None
            for key, bound in (('cpu_percent', 10**6), ('mem_usage_bytes', 2**50),
                               ('mem_limit_bytes', 2**50), ('mem_percent', 100)):
                value = row.get(key)
                if type(value) in (int, float) and 0 <= value <= bound:
                    item[key] = value
            clean.append(item)
        return {'status': 'ok', 'rows': clean, 'reason': '', 'collected_at': data['collected_at']}
    except FileNotFoundError:
        return result('unavailable', reason='snapshot_missing')
    except (OSError, ValueError, TypeError):
        return result('unavailable', reason='snapshot_invalid')


def ssh_metrics(enabled, path=SSH_SNAPSHOT):
    """Read the aggregated failed-login counter written by the root collector."""
    if not enabled:
        return result('disabled')
    try:
        data = read_json(path, 8192)
        if not isinstance(data, dict) or type(data.get('collected_at')) is not int:
            raise ValueError
        age = time.time() - data['collected_at']
        if age < -10 or age > 120:
            return result('unavailable', reason='snapshot_stale')
        if data.get('status') != 'ok':
            return result('unavailable', reason='collector_unavailable')
        rows = data.get('rows')
        if not isinstance(rows, list) or not 1 <= len(rows) <= 4:
            raise ValueError
        clean = []
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError
            failed = row.get('failed')
            if type(failed) is not int or not 0 <= failed <= 10**15:
                raise ValueError
            clean.append({'name': text(row.get('name', ''), 128) or 'ssh', 'failed': failed})
        return {'status': 'ok', 'rows': clean, 'reason': '', 'collected_at': data['collected_at']}
    except FileNotFoundError:
        return result('unavailable', reason='snapshot_missing')
    except (OSError, ValueError, TypeError):
        return result('unavailable', reason='snapshot_invalid')


def smart_metrics(enabled, path=SMART_SNAPSHOT):
    """Read aggregated SMART predictors written by the root collector."""
    if not enabled:
        return result('disabled')
    try:
        data = read_json(path, 65536)
        if not isinstance(data, dict) or type(data.get('collected_at')) is not int:
            raise ValueError
        age = time.time() - data['collected_at']
        if age < -10 or age > 120:
            return result('unavailable', reason='snapshot_stale')
        if data.get('status') != 'ok':
            return result('unavailable', reason=text(data.get('reason', ''), 64) or 'collector_unavailable')
        rows = data.get('rows')
        if not isinstance(rows, list) or len(rows) > MAX_DISKS:
            raise ValueError
        clean = []
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError
            name = text(row.get('name', ''), 64)
            if not name:
                raise ValueError
            item = {'name': name, 'model': text(row.get('model', ''), 128)}
            for key in ('reallocated', 'pending'):
                value = row.get(key)
                item[key] = value if type(value) is int and 0 <= value <= 10**15 else None
            wear = row.get('wear')
            item['wear'] = wear if type(wear) is int and 0 <= wear <= 100 else None
            item['critical'] = row.get('critical') if type(row.get('critical')) is bool else False
            clean.append(item)
        return {'status': 'ok', 'rows': clean, 'reason': '', 'collected_at': data['collected_at']}
    except FileNotFoundError:
        return result('unavailable', reason='snapshot_missing')
    except (OSError, ValueError, TypeError):
        return result('unavailable', reason='snapshot_invalid')


def update_metrics(enabled):
    """Count of available OS updates from the read-only, cached package check."""
    if not enabled:
        return result('disabled')
    data = update_check.check()
    if data.get('status') != 'ok':
        return result('unavailable', reason=data.get('reason', '') or 'check_failed')
    count = data.get('count')
    if type(count) is not int or not 0 <= count <= 10**6:
        return result('unavailable', reason='invalid_count')
    return result('ok', [{'name': 'updates', 'count': count}])


def power_metrics(enabled, base=POWER_SUPPLY):
    """Battery/UPS state from /sys/class/power_supply; read-only, no new privileges.
    Nodes without a battery/UPS report 'unavailable', not an error."""
    if not enabled:
        return result('disabled')
    try:
        entries = sorted(entry for entry in base.iterdir() if entry.is_dir())
    except OSError:
        return result('unavailable', reason='no_power_supply')
    rows = []
    for entry in entries:
        kind = _read_sensor(entry / 'type', 32) or 'unknown'
        status = _read_sensor(entry / 'status', 32)
        row = {'name': entry.name[:64], 'type': kind, 'status': status}
        capacity = _read_sensor(entry / 'capacity', 8)
        if capacity.isdigit():
            percent = int(capacity)
            if 0 <= percent <= 100:
                row['percent'] = percent
        online = _read_sensor(entry / 'online', 4)
        if online in ('0', '1'):
            row['online'] = online == '1'
        rows.append(row)
        if len(rows) >= MAX_POWER_DEVICES:
            break
    if not rows:
        return result('unavailable', reason='no_power_supply')
    return result('ok', rows)


def _read_sensor(path, limit=64):
    try:
        return text(path.read_text(), limit).strip()
    except OSError:
        return ''


def _hwmon_rows(base):
    rows = []
    try:
        entries = sorted(base.glob('hwmon*'))
    except OSError:
        return rows
    for entry in entries:
        chip = _read_sensor(entry / 'name') or entry.name
        try:
            inputs = sorted(entry.glob('temp*_input'))
        except OSError:
            continue
        for input_path in inputs:
            try:
                raw = int(input_path.read_text().strip())
            except (OSError, ValueError):
                continue
            temp = raw / 1000.0
            if not -50 <= temp <= 150:
                continue  # Faulty sensors report impossible values; skip them.
            label = _read_sensor(input_path.with_name(input_path.name[:-6] + '_label'))
            name = f'{chip}/{label or input_path.name[:-6]}'
            rows.append({'name': name[:128], 'temp': round(temp, 1)})
            if len(rows) >= MAX_SENSORS:
                return rows
    return rows


def _thermal_rows(base):
    rows = []
    try:
        entries = sorted(base.glob('thermal_zone*'))
    except OSError:
        return rows
    for entry in entries:
        kind = _read_sensor(entry / 'type') or entry.name
        try:
            raw = int((entry / 'temp').read_text().strip())
        except (OSError, ValueError):
            continue
        temp = raw / 1000.0
        if not -50 <= temp <= 150:
            continue
        rows.append({'name': f'{kind}/{entry.name}'[:128], 'temp': round(temp, 1)})
        if len(rows) >= MAX_SENSORS:
            break
    return rows


def temperature_metrics(enabled, hwmon=HWMON, thermal=THERMAL):
    """Read CPU/disk temperatures from hwmon and thermal sysfs; no new privileges."""
    if not enabled:
        return result('disabled')
    rows = []
    seen = set()
    for row in _hwmon_rows(hwmon) + _thermal_rows(thermal):
        if row['name'] in seen:
            continue
        seen.add(row['name'])
        rows.append(row)
        if len(rows) >= MAX_SENSORS:
            break
    if not rows:
        return result('unavailable', reason='no_sensors')
    return result('ok', rows)


class ModuleMonitor:
    """One daemon worker, bounded subprocess calls, cached results."""
    def __init__(self):
        self._lock = threading.Lock()
        self._snapshot = {key: result('pending') for key in MODULES}
        self._stop = threading.Event()

    def start(self):
        threading.Thread(target=self._run, name='ospulse-modules', daemon=True).start()

    def snapshot(self):
        with self._lock:
            return self._snapshot

    def close(self):
        self._stop.set()

    def _run(self):
        while not self._stop.is_set():
            try:
                docker, units, temperatures, ssh, smart, updates_enabled, power_enabled = configuration()
            except (OSError, ValueError, TypeError):
                updates = {key: result('error', reason='invalid_config') for key in MODULES}
            else:
                updates = {}
                for key, collect in [('docker', lambda: docker_metrics(docker)), ('systemd', lambda: service_metrics(units)),
                                     ('temperatures', lambda: temperature_metrics(temperatures)),
                                     ('ssh', lambda: ssh_metrics(ssh)),
                                     ('smart', lambda: smart_metrics(smart)),
                                     ('updates', lambda: update_metrics(updates_enabled)),
                                     ('power', lambda: power_metrics(power_enabled))]:
                    try:
                        updates[key] = collect()
                    except Exception:
                        # Optional collectors must never interrupt the core agent.
                        updates[key] = result('error', reason='collection_failed')
            with self._lock:
                self._snapshot = updates
            self._stop.wait(PERIOD)
