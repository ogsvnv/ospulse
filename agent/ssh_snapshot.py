#!/usr/bin/env python3
"""Root-owned, fixed-function SSH failed-login counter collector. No agent input.

Counts aggregated failed SSH login attempts from the local authentication log
without ever transmitting raw log lines, usernames or addresses. State lives in
the preserved runtime directory, so the counter is cumulative since boot and
survives collector restarts; a reboot starts a new counter.
"""
import grp
import json
import os
import tempfile
import time
from pathlib import Path

DIRECTORY = Path('/run/ospulse-ssh')
LOGS = (Path('/var/log/auth.log'), Path('/var/log/secure'))
STATE = DIRECTORY / 'state.json'
MAX_SCAN_BYTES = 16 * 1024 * 1024
MAX_STATE_BYTES = 4096
# sshd failure markers only; PAM-generic messages of other services are excluded.
PATTERNS = ('Failed password', 'Invalid user')


def scan(path, inode, offset):
    """Count new failure lines after offset. Returns (delta, inode, offset).

    The saved offset always points at a line boundary. Handles rotation
    (inode change or truncation) by rescanning from the start and keeps a
    trailing partial line for the next run to avoid miscounts.
    """
    try:
        stat = path.stat()
    except OSError:
        return 0, None, offset
    if inode != stat.st_ino or stat.st_size < offset:
        offset = 0
    if stat.st_size == offset:
        return 0, stat.st_ino, offset
    delta = 0
    with path.open('rb') as stream:
        stream.seek(offset)
        data = stream.read(min(stat.st_size - offset, MAX_SCAN_BYTES))
        if data and not data.endswith(b'\n'):
            head, separator, _ = data.rpartition(b'\n')
            if separator:
                data = head
                offset += len(head) + 1
            else:
                data = b''  # Whole buffer is one partial line; rescan next run.
        else:
            offset += len(data)
        for line in data.split(b'\n'):
            text = line.decode('utf-8', 'replace')
            if any(pattern in text for pattern in PATTERNS):
                delta += 1
    return delta, stat.st_ino, offset


def collect(state):
    """Return (count, state). Raises on unrecoverable errors."""
    files = state.get('files') if isinstance(state.get('files'), dict) else {}
    count = state.get('count') if type(state.get('count')) is int and state.get('count') >= 0 else 0
    updated = {}
    found = False
    for path in LOGS:
        entry = files.get(str(path)) if isinstance(files.get(str(path)), dict) else {}
        inode = entry.get('inode') if type(entry.get('inode')) is int else None
        offset = entry.get('offset') if type(entry.get('offset')) is int and entry.get('offset') >= 0 else 0
        delta, new_inode, new_offset = scan(path, inode, offset)
        if new_inode is not None:
            found = True
            updated[str(path)] = {'inode': new_inode, 'offset': new_offset}
        count += delta
    if not found:
        raise FileNotFoundError('no authentication log')
    return count, {'count': count, 'files': updated}


def write_json(path, data, limit=MAX_STATE_BYTES):
    fd, tmp = tempfile.mkstemp(dir=DIRECTORY)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(data, stream, ensure_ascii=False)
        os.chown(tmp, 0, grp.getgrnam('ospulse').gr_gid)
        os.chmod(tmp, 0o640)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def main():
    data = {'collected_at': int(time.time()), 'status': 'ok',
            'rows': [{'name': 'ssh', 'failed': 0}]}
    try:
        state = json.loads(STATE.read_text()) if STATE.exists() else {}
        if not isinstance(state, dict) or len(STATE.read_bytes()) > MAX_STATE_BYTES:
            state = {}
    except (OSError, ValueError):
        state = {}
    try:
        count, state = collect(state)
        data['rows'][0]['failed'] = count
        write_json(STATE, state)
    except (OSError, ValueError, TypeError):
        data['status'] = 'unavailable'
    write_json(DIRECTORY / 'snapshot.json', data)


if __name__ == '__main__':
    main()