#!/usr/bin/env python3
"""Root-owned, fixed-function Docker inventory collector. No agent input."""
import grp
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

DIRECTORY = Path('/run/ospulse-docker')
DOCKER = ['/usr/bin/docker', '--host', 'unix:///var/run/docker.sock']
MAX = 48
FORMAT = '{"id":{{json .Id}},"name":{{json .Name}},"image":{{json .Config.Image}},"state":{{json .State.Status}},"health":{{if .State.Health}}{{json .State.Health.Status}}{{else}}null{{end}},"started_at":{{json .State.StartedAt}},"restarts":{{json .RestartCount}}}'


def command(args):
    return subprocess.run(DOCKER + args, check=True, capture_output=True, text=True,
                          timeout=8, env={'PATH': '/usr/bin:/bin', 'HOME': '/root'}).stdout


def collect():
    ids = command(['ps', '-a', '--last', str(MAX), '--format', '{{.ID}}']).split()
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
