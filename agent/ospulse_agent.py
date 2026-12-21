import argparse
import http.client
import json
import os
import platform
import re
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

import psutil

import website_client
from buffer import MetricBuffer
from monitor_modules import ModuleMonitor

VERSION = "26.12.12.1"
_DEFAULT_VERSION = VERSION
_CALVER_VERSION = re.compile(
    r"\d{2}\.(?:0[1-9]|1[0-2])\.(?:0[1-9]|[12]\d|3[01])\.[1-9]\d*"
)


def load_version(path=Path("/etc/ospulse/version")):
    """Read the deployed version without making the agent depend on Django."""
    try:
        value = path.read_text(encoding="utf-8").strip()
    except OSError:
        return _DEFAULT_VERSION
    if _CALVER_VERSION.fullmatch(value):
        try:
            datetime.strptime(
                "20" + ".".join(value.split(".")[:3]), "%Y.%m.%d"
            )
        except ValueError:
            return _DEFAULT_VERSION
        return value
    return _DEFAULT_VERSION


VERSION = load_version()


def validate_config(config):
    if not isinstance(config, dict):
        raise ValueError("Invalid configuration")
    url = config.get("url", "")
    if not isinstance(url, str):
        raise ValueError("Invalid URL")
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ("", "/"):
        raise ValueError("Expected HTTPS server origin")
    if "\\" in url or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url):
        raise ValueError("Invalid URL")
    token = config.get("token", "")
    if not isinstance(token, str) or not 1 <= len(token) <= 249 or not token.isascii() or any(c.isspace() or ord(c) < 33 for c in token):
        raise ValueError("Invalid host token")
    interval = config.get("interval", 5)
    if type(interval) is not int or not 1 <= interval <= 15:
        raise ValueError("Interval must be 1–15 seconds")
    return {"url": url.rstrip("/"), "token": token, "interval": interval}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def upload(config, metrics):
    req = urllib.request.Request(config["url"] + "/api/ingest/", json.dumps({**metrics, 'agent_version': VERSION, 'command_protocol': 2},ensure_ascii=False).encode(),
                                 {"Authorization": "Bearer " + config["token"], "Content-Type": "application/json"})
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=10) as response:
        payload = json.load(response)
        if response.status != 200 or payload.get("ok") is not True:
            raise ValueError("Unexpected server response")
        return payload


# Only the time-series that belongs in Sample.metrics is buffered; state such as
# modules, website probes and inventory rides on the live heartbeat instead.
_BUFFERED_KEYS = ('cpu', 'ram', 'swap', 'disk', 'rx', 'tx', 'uptime', 'load', 'os', 'devices')


def sample_payload(metrics):
    return {key: metrics[key] for key in _BUFFERED_KEYS if key in metrics}


def post_buffered(config, samples):
    req = urllib.request.Request(config["url"] + "/api/ingest/buffered/", json.dumps({'samples': samples}, ensure_ascii=False).encode(),
                                 {"Authorization": "Bearer " + config["token"], "Content-Type": "application/json"})
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=10) as response:
        payload = json.load(response)
        if response.status != 200 or payload.get("ok") is not True:
            raise ValueError("Unexpected server response")
        return payload


def flush_buffer(config, buffer, batch=100):
    """Re-send buffered measurements in order; returns how many were acknowledged.

    Never raises: a network failure simply stops the drain and leaves the
    uncommitted tail in the buffer for the next iteration.
    """
    if not buffer.enabled:
        return 0
    entries = buffer.plan()
    if not entries:
        return 0
    flushed = 0
    for start in range(0, len(entries), batch):
        chunk = entries[start:start + batch]
        try:
            post_buffered(config, chunk)
        except (OSError, ValueError, TypeError, http.client.HTTPException):
            break
        buffer.commit(len(chunk))
        flushed += len(chunk)
    if buffer.pending == 0:
        buffer.clear()
    return flushed


def _buffer_failure(buffer, metrics):
    """Store a missed measurement and log progress without flooding the journal."""
    if buffer is None:
        return
    if buffer.append(sample_payload(metrics)):
        pending = buffer.pending
        if pending == 1 or pending % 60 == 0:
            print(f"Server unreachable; buffering locally ({pending} pending)", flush=True)


def report_command(config, command_id, status, result=None, error=''):
    payload = json.dumps({
        'status': status, 'result': result or {}, 'error': error[:256],
    }).encode()
    request = urllib.request.Request(
        f"{config['url']}/api/agent/commands/{command_id}/result/", payload,
        {'Authorization': 'Bearer ' + config['token'], 'Content-Type': 'application/json'},
    )
    with urllib.request.build_opener(NoRedirect()).open(request, timeout=10) as response:
        if response.status != 200 or json.load(response).get('ok') is not True:
            raise ValueError('Unexpected command response')


def execute_command(command):
    command_type = command.get('type')
    if command_type == 'REFRESH_INVENTORY':
        inventory.cache_clear()
        return {'status': 'succeeded', 'result': {'scheduled': 'inventory_refresh'}}
    if command_type == 'COLLECT_DIAGNOSTICS':
        return {'status': 'succeeded', 'result': {
            'hostname': platform.node()[:128], 'os': platform.platform()[:256],
            'python': platform.python_version(), 'agent_version': VERSION,
            'uptime': max(0, time.time() - psutil.boot_time()),
            'load': list(os.getloadavg()) if hasattr(os, 'getloadavg') else [],
            'disk_root_percent': psutil.disk_usage('/').percent,
        }}
    if command_type == 'UPDATE_AGENT':
        target_version = command.get('params', {}).get('target_version', '')
        if not isinstance(target_version, str) or not _CALVER_VERSION.fullmatch(target_version):
            return {'status': 'failed', 'result': {}, 'error': 'invalid_target_version'}
        try:
            directory = Path('/run/ospulse-agent-update')
            fd, temporary = tempfile.mkstemp(prefix='.target-', dir=directory)
            with os.fdopen(fd, 'w', encoding='ascii') as stream:
                stream.write(target_version + '\n')
            os.chmod(temporary, 0o660)
            os.replace(temporary, directory / 'target-version')
        except OSError:
            return {'status': 'failed', 'result': {}, 'error': 'update_helper_unavailable'}
        return {'status': 'updating', 'result': {'target_version': target_version}}
    if command_type == 'RESTART_AGENT':
        return {'status': 'succeeded', 'result': {'restart': 'requested'}}
    return {'status': 'failed', 'result': {}, 'error': 'unsupported_command'}


@lru_cache(maxsize=1)
def inventory(_five_minute_slot):
    try:
        os_info=platform.freedesktop_os_release()
    except OSError:
        os_info={}
    model=platform.processor()
    try:
        for line in Path('/proc/cpuinfo').read_text().splitlines():
            if line.startswith('model name') and ':' in line:
                model=line.split(':',1)[1].strip()
                break
    except OSError:
        pass
    return dict(cpu_model=model[:256],physical_cores=psutil.cpu_count(logical=False),
                logical_cores=psutil.cpu_count(),ram_total=psutil.virtual_memory().total,
                swap_total=psutil.swap_memory().total,
                distribution=os_info.get('PRETTY_NAME',platform.system())[:256],
                kernel=platform.release()[:256],architecture=platform.machine()[:256])


def disk_metrics():
    rows=[]
    seen=set()
    try:
        partitions=psutil.disk_partitions(all=False)
    except (OSError,psutil.Error):
        return []
    for part in partitions:
        if part.fstype in ('tmpfs','devtmpfs','overlay','squashfs','proc','sysfs','cgroup','cgroup2','nfs','nfs4','cifs','smb3','fuse.sshfs'):
            continue
        try:
            device=os.stat(part.mountpoint).st_dev
            if device in seen:
                continue
            usage=psutil.disk_usage(part.mountpoint)
        except (OSError,ValueError,psutil.Error):
            continue
        seen.add(device)
        rows.append(dict(device=part.device[:256],mount=part.mountpoint[:256],fstype=part.fstype[:256],
                         total=usage.total,used=usage.used,free=usage.free,percent=usage.percent))
        if len(rows)>=64:
            break
    return rows


def interface_metrics(previous,current,elapsed):
    try:
        states=psutil.net_if_stats()
    except (OSError,psutil.Error):
        states={}
    rows=[]
    for name,counters in sorted(current.items())[:128]:
        old=previous.get(name)
        def rate(key):
            if old is None or getattr(counters,key)<getattr(old,key):
                return None
            return (getattr(counters,key)-getattr(old,key))/elapsed
        rows.append(dict(name=name[:256],up=states[name].isup if name in states else None,
                         rx=rate('bytes_recv'),tx=rate('bytes_sent'),
                         errors_in=counters.errin,errors_out=counters.errout))
    return rows


MAX_DISK_DEVICES = 32
MAX_INTERFACE_DEVICES = 64


def disk_counters():
    try:
        return psutil.disk_io_counters(perdisk=True) or {}
    except (OSError, ValueError, psutil.Error):
        return {}


def device_metrics(previous_disks, current_disks, previous_interfaces, current_interfaces, elapsed):
    """Per-device rates for history: disks (IOPS/throughput) and interfaces
    (throughput/errors). Cardinality is capped per node; counters that wrap or
    disappear yield no row instead of invented values. Disk error counters are
    not exposed by psutil; disk health errors are covered by the SMART module."""
    devices = {}
    for name, counters in sorted(current_disks.items())[:MAX_DISK_DEVICES]:
        old = previous_disks.get(name)
        if old is None:
            continue
        values = {}
        complete = True
        for key, field in (('r', 'read_count'), ('w', 'write_count'),
                           ('rb', 'read_bytes'), ('wb', 'write_bytes')):
            value = getattr(counters, field, None)
            previous_value = getattr(old, field, None)
            if not isinstance(value, int) or not isinstance(previous_value, int) or value < previous_value:
                complete = False
                break
            values[key] = max(0, value - previous_value) / elapsed
        if not complete:
            continue
        devices['disk:' + name[:64]] = values
    for name, counters in sorted(current_interfaces.items())[:MAX_INTERFACE_DEVICES]:
        old = previous_interfaces.get(name)
        if old is None:
            continue
        values = {}
        complete = True
        for key, fields in (('rx', ('bytes_recv',)), ('tx', ('bytes_sent',)), ('err', ('errin', 'errout'))):
            total = 0
            for field in fields:
                value = getattr(counters, field)
                if value < getattr(old, field):
                    complete = False
                    break
                total += value - getattr(old, field)
            if not complete:
                break
            values[key] = total / elapsed
        if not complete:
            continue
        devices['iface:' + name[:64]] = values
    return devices


def collect(old, started):
    now = time.monotonic()
    previous, previous_interfaces, previous_disks = old
    net = psutil.net_io_counters()
    interfaces = psutil.net_io_counters(pernic=True,nowrap=False)
    elapsed = max(now - started, 0.001)
    metrics = dict(cpu=psutil.cpu_percent(), ram=psutil.virtual_memory().percent,
                   swap=psutil.swap_memory().percent, disk=psutil.disk_usage("/").percent,
                   rx=max(0, net.bytes_recv-previous.bytes_recv)/elapsed,
                   tx=max(0, net.bytes_sent-previous.bytes_sent)/elapsed,
                   uptime=max(0, time.time()-psutil.boot_time()),
                   load=os.getloadavg()[0], os=platform.platform())
    try:
        metrics['inventory']=inventory(int(now//300))
    except (OSError,ValueError,psutil.Error):
        pass
    metrics['disks']=disk_metrics()
    metrics['interfaces']=interface_metrics(previous_interfaces,interfaces,elapsed)
    disks=disk_counters()
    metrics['devices']=device_metrics(previous_disks,disks,previous_interfaces,interfaces,elapsed)
    return metrics, (net,interfaces,disks), now


def run(check=False):
    config = validate_config(json.loads(Path(os.getenv("OSPULSE_CONFIG", "/etc/ospulse/agent.json")).read_text()))
    old, started = (psutil.net_io_counters(),psutil.net_io_counters(pernic=True,nowrap=False),disk_counters()), time.monotonic()
    failed = False
    psutil.cpu_percent()
    monitor = ModuleMonitor()
    monitor.start()
    # Offline buffer is disabled for --check (single-shot) and degrades to no-op
    # when its directory is not writable, so the agent behaves as before.
    buffer = None if check else MetricBuffer(os.getenv("OSPULSE_BUFFER_DIR", "/var/lib/ospulse-agent"))
    website_stop = None if check else website_client.start(config, urllib.request.build_opener(NoRedirect()))
    try:
        while True:
            time.sleep(1 if check else config["interval"])
            metrics, old, started = collect(old, started)
            try:
                mode, hosts = website_client.read_policy()
                # Drain the offline buffer first so older measurements arrive before
                # the live one and the server sees them in chronological order.
                flushed = 0 if buffer is None else flush_buffer(config, buffer)
                response = upload(config, {**metrics, 'modules': monitor.snapshot(),
                                           'website_probe':'enabled' if website_client.enabled(mode) else 'disabled',
                                           'website_probe_origins':website_client.advertised_origins(mode, hosts),
                                           'website_probe_policy':mode})
                response = response or {}
                restart_requested = False
                for command in response.get('commands', []):
                    command_id = command.get('id')
                    if not isinstance(command_id, str):
                        continue
                    try:
                        outcome = execute_command(command)
                        report_command(config, command_id, outcome['status'],
                                       outcome.get('result'), outcome.get('error', ''))
                        restart_requested |= command.get('type') == 'RESTART_AGENT' and outcome['status'] == 'succeeded'
                    except (OSError, ValueError, http.client.HTTPException):
                        print('Command execution/report failed', flush=True)
                if restart_requested:
                    return 0
                if failed:
                    print("Upload recovered", flush=True)
                    if flushed:
                        print(f"Flushed {flushed} buffered measurement(s)", flush=True)
                    failed = False
                if check:
                    print("HTTPS and host token: OK (sample submitted)")
                    return 0
            except urllib.error.HTTPError as exc:
                failed = True
                _buffer_failure(buffer, metrics)
                print("Upload failed: HTTP", exc.code, flush=True)
                if check:
                    return 1
            except (OSError, ValueError, AttributeError, http.client.HTTPException) as exc:
                failed = True
                _buffer_failure(buffer, metrics)
                print("Upload failed:", type(exc).__name__, flush=True)
                if check:
                    return 1

    finally:
        if website_stop:
            website_stop.set()
        monitor.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", action="version", version=f"OSPulse Agent {VERSION}")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    try:
        raise SystemExit(run(args.check))
    except (OSError, ValueError, TypeError):
        print("Invalid or unreadable agent configuration")
        raise SystemExit(1)
