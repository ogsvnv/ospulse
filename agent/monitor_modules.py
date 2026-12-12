"""Local, opt-in monitoring modules. Never execute commands supplied by the server."""
import json
import re
import subprocess
import threading
import time
from pathlib import Path

CONFIG = Path('/etc/ospulse/modules.json')
DOCKER_SNAPSHOT = Path('/run/ospulse-docker/snapshot.json')
UNIT = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.@:\\-]{0,119}\.service')
MAX_SERVICES = 16
MAX_CONTAINERS = 256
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
    if not isinstance(data, dict) or set(data) - {'docker', 'systemd'}:
        raise ValueError('Invalid module config')
    docker = data.get('docker', False)
    units = data.get('systemd', [])
    if type(docker) is not bool or not isinstance(units, list) or len(units) > MAX_SERVICES:
        raise ValueError('Invalid module config')
    if any(not isinstance(unit, str) or not UNIT.fullmatch(unit) for unit in units):
        raise ValueError('Invalid service name')
    return docker, list(dict.fromkeys(units))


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
            clean.append(item)
        return {'status': 'ok', 'rows': clean, 'reason': '', 'collected_at': data['collected_at']}
    except FileNotFoundError:
        return result('unavailable', reason='snapshot_missing')
    except (OSError, ValueError, TypeError):
        return result('unavailable', reason='snapshot_invalid')


class ModuleMonitor:
    """One daemon worker, bounded subprocess calls, cached results."""
    def __init__(self):
        self._lock = threading.Lock()
        self._snapshot = {key: result('pending') for key in ('docker', 'systemd')}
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
                docker, units = configuration()
            except (OSError, ValueError, TypeError):
                updates = {key: result('error', reason='invalid_config') for key in ('docker', 'systemd')}
            else:
                updates = {}
                for key, collect in [('docker', lambda: docker_metrics(docker)), ('systemd', lambda: service_metrics(units))]:
                    try:
                        updates[key] = collect()
                    except Exception:
                        # Optional collectors must never interrupt the core agent.
                        updates[key] = result('error', reason='collection_failed')
            with self._lock:
                self._snapshot = updates
            self._stop.wait(PERIOD)
