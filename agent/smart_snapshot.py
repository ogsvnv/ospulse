#!/usr/bin/env python3
"""Root-owned, fixed-function SMART collector. No agent input.

Runs smartctl read-only for whole block devices and forwards only aggregated
predictors (reallocated/pending sectors, wear, critical flag). Raw attribute
tables, serial numbers and other vendor data are never transmitted.
"""
import grp
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

DIRECTORY = Path('/run/ospulse-smart')
BLOCK = Path('/sys/block')
SMARTCTL = '/usr/sbin/smartctl'
MAX_DISKS = 16
TIMEOUT = 10
DISK = re.compile(r'(sd[a-z]{1,3}|hd[a-z]|vd[a-z]{1,3}|xvd[a-z]{1,3}|nvme[0-9]{1,3}n[0-9]{1,3}|mmcblk[0-9]{1,3})')
NAME = re.compile(r'[A-Za-z0-9]{1,64}')
# ATA attribute identifiers of the aggregated predictors.
ATA_REALLOCATED = 5
ATA_PENDING = 197
ATA_WEAR = 177


def text(value, limit):
    return ''.join(c for c in str(value) if 32 <= ord(c) != 127)[:limit]


def smartctl_path():
    found = shutil.which('smartctl')
    if found:
        return found
    return SMARTCTL if os.access(SMARTCTL, os.X_OK) else None


def disks():
    try:
        names = sorted(entry.name for entry in BLOCK.iterdir())
    except OSError:
        return []
    return [name for name in names if DISK.fullmatch(name)][:MAX_DISKS]


def command(smartctl, args):
    completed = subprocess.run([smartctl, '-j', '-n', 'standby', '-A', *args],
                               capture_output=True, timeout=TIMEOUT)
    return completed.stdout


def raw_value(attribute):
    raw = attribute.get('raw')
    if isinstance(raw, dict):
        raw = raw.get('value')
    return raw if type(raw) is int else None


def parse(data):
    """Aggregate smartctl JSON into predictors. Returns None when SMART is unreadable."""
    if not isinstance(data, dict):
        return None
    device = data.get('device')
    if not isinstance(device, dict):
        return None
    name = NAME.fullmatch(Path(str(device.get('name', ''))).name)
    if not name:
        return None
    row = {'name': name.group(), 'model': text(device.get('model', ''), 128),
           'reallocated': None, 'pending': None, 'wear': None, 'critical': False}
    attributes = data.get('ata_smart_attributes')
    if isinstance(attributes, dict) and isinstance(attributes.get('table'), list):
        found = False
        for attribute in attributes['table']:
            if not isinstance(attribute, dict):
                continue
            found = True
            if text(attribute.get('when_failed', ''), 64):
                row['critical'] = True
            identifier = attribute.get('id')
            if identifier == ATA_REALLOCATED:
                row['reallocated'] = raw_value(attribute)
            elif identifier == ATA_PENDING:
                row['pending'] = raw_value(attribute)
            elif identifier == ATA_WEAR:
                value = attribute.get('value')
                row['wear'] = value if type(value) is int and 0 <= value <= 100 else None
        if found:
            return row
        return None
    log = data.get('nvme_smart_health_information_log')
    if isinstance(log, dict):
        used = log.get('percentage_used')
        if type(used) is int and 0 <= used <= 100:
            row['wear'] = 100 - used
        warning = log.get('critical_warning')
        if type(warning) is int and warning != 0:
            row['critical'] = True
        return row
    return None


def collect():
    """Return (status, reason, rows). Missing smartctl or unreadable SMART is not normal."""
    smartctl = smartctl_path()
    if not smartctl:
        return 'unavailable', 'smartctl_missing', []
    rows = []
    for name in disks():
        try:
            row = parse(json.loads(command(smartctl, ['/dev/' + name]).decode('utf-8', 'replace')))
        except (OSError, ValueError, TypeError, subprocess.SubprocessError):
            row = None
        if row is not None:
            rows.append(row)
    if not rows:
        return 'unavailable', 'no_smart_data', []
    return 'ok', '', rows


def main():
    data = {'collected_at': int(time.time()), 'status': 'ok', 'reason': '', 'rows': []}
    try:
        data['status'], data['reason'], data['rows'] = collect()
    except (OSError, ValueError, TypeError):
        data['status'], data['reason'] = 'unavailable', 'collect_error'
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