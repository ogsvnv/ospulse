#!/usr/bin/env python3
"""Root-owned, fixed-function Docker inventory collector. No agent input."""
import grp
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

DIRECTORY = Path('/run/ospulse-docker')
DOCKER = ['/usr/bin/docker', '--host', 'unix:///var/run/docker.sock']
MAX = 256
FORMAT = '{"id":{{json .Id}},"name":{{json .Name}},"image":{{json .Config.Image}},"state":{{json .State.Status}},"health":{{with index .State "Health"}}{{json .Status}}{{else}}null{{end}},"started_at":{{json .State.StartedAt}},"restarts":{{json .RestartCount}}}'
STATS_FORMAT = '{"name":{{json .Name}},"cpu":{{json .CPUPerc}},"mem":{{json .MemUsage}},"memp":{{json .MemPerc}}}'
SIZE = re.compile(r'([0-9]+(?:\.[0-9]+)?)([KMGTPE]?)(i?)B', re.IGNORECASE)
PERCENT = re.compile(r'([0-9]+(?:\.[0-9]+)?)%')
MAX_BYTES = 2**50


def command(args):
    return subprocess.run(DOCKER + args, check=True, capture_output=True, text=True,
                          timeout=8, env={'PATH': '/usr/bin:/bin', 'HOME': '/root'}).stdout


def parse_size(value):
    """Docker human size (e.g. '12.5MiB') to bytes; binary 'iB' units are 1024-based."""
    match = SIZE.fullmatch(value.strip()) if isinstance(value, str) else None
    if not match:
        return None
    number, prefix, binary = match.groups()
    scale = 1 if not prefix else (1024 if binary else 1000) ** ('KMGTPE'.index(prefix.upper()) + 1)
    result = float(number) * scale
    return int(result) if 0 <= result <= MAX_BYTES else None


def parse_percent(value, maximum):
    match = PERCENT.fullmatch(value.strip()) if isinstance(value, str) else None
    if not match:
        return None
    result = float(match.group(1))
    return result if 0 <= result <= maximum else None


def collect_stats(ids):
    """Resource stats for running containers; empty dict on any failure (inventory stays usable)."""
    if not ids:
        return {}
    try:
        output = command(['stats', '--no-stream', '--format', STATS_FORMAT, '--', *ids])
    except (OSError, subprocess.SubprocessError, ValueError, TypeError) as error:
        # Degrade silently for the operator; the journal of the root service is the node log.
        print(f'ospulse-docker: stats unavailable: {error}', file=sys.stderr)
        return {}
    stats = {}
    for line in output.splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if not isinstance(item, dict) or set(item) != {'name', 'cpu', 'mem', 'memp'}:
            continue
        name = (item.get('name') or '').lstrip('/')[:128]
        if not name:
            continue
        row = {}
        cpu = parse_percent(item.get('cpu'), 10**6)
        if cpu is not None:
            row['cpu_percent'] = cpu
        mem_percent = parse_percent(item.get('memp'), 100)
        if mem_percent is not None:
            row['mem_percent'] = mem_percent
        usage, _, limit = (item.get('mem') or '').partition('/')
        used = parse_size(usage)
        if used is not None:
            row['mem_usage_bytes'] = used
        total = parse_size(limit)
        if total is not None:
            row['mem_limit_bytes'] = total
        if row:
            stats[name] = row
    return stats


def collect():
    ids = command(['ps', '-a', '--format', '{{.ID}}']).split()
    if len(ids) > MAX or any(len(cid) != 12 or any(c not in '0123456789abcdef' for c in cid) for cid in ids):
        raise ValueError('Invalid IDs')
    if not ids:
        return []
    output = command(['inspect', '--type', 'container', '--format', FORMAT, '--', *ids])
    rows = []
    for line in output.splitlines():
        item = json.loads(line)
        if set(item) != {'id','name','image','state','health','started_at','restarts'}:
            raise ValueError('Invalid inventory')
        for key in ('id','name','image','state','health','started_at'):
            value = item[key]
            if value is not None and not isinstance(value, str):
                raise ValueError('Invalid field')
            item[key] = (value or '').lstrip('/')[:256 if key == 'image' else 128]
        rows.append(item)
    stats = collect_stats([row['id'] for row in rows if row['state'] == 'running'])
    for row in rows:
        row.update(stats.get(row['name'], {}))
    return rows


def main():
    data = {'collected_at': int(time.time()), 'status': 'ok', 'rows': []}
    try:
        data['rows'] = collect()
    except (OSError, subprocess.SubprocessError, ValueError, TypeError):
        data['status'] = 'unavailable'
    fd, tmp = tempfile.mkstemp(dir=DIRECTORY)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(data, stream, ensure_ascii=False)
        os.chown(tmp, 0, grp.getgrnam('ospulse').gr_gid)
        os.chmod(tmp, 0o640)
        os.replace(tmp, DIRECTORY / 'snapshot.json')
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


if __name__ == '__main__':
    main()
