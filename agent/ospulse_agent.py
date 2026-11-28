import argparse
import http.client
import json
import os
import platform
import time
import urllib.request
import urllib.error
from urllib.parse import urlsplit
from pathlib import Path
import psutil

VERSION = "0.1.1"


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
    req = urllib.request.Request(config["url"] + "/api/ingest/", json.dumps({**metrics, 'agent_version': VERSION}).encode(),
                                 {"Authorization": "Bearer " + config["token"], "Content-Type": "application/json"})
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=10) as response:
        if response.status != 200 or json.load(response).get("ok") is not True:
            raise ValueError("Unexpected server response")


def collect(old, started):
    now = time.monotonic()
    net = psutil.net_io_counters()
    elapsed = max(now - started, 0.001)
    metrics = dict(cpu=psutil.cpu_percent(), ram=psutil.virtual_memory().percent,
                   swap=psutil.swap_memory().percent, disk=psutil.disk_usage("/").percent,
                   rx=max(0, net.bytes_recv-old.bytes_recv)/elapsed,
                   tx=max(0, net.bytes_sent-old.bytes_sent)/elapsed,
                   uptime=max(0, time.time()-psutil.boot_time()),
                   load=os.getloadavg()[0], os=platform.platform())
    return metrics, net, now


def run(check=False):
    config = validate_config(json.loads(Path(os.getenv("OSPULSE_CONFIG", "/etc/ospulse/agent.json")).read_text()))
    old, started = psutil.net_io_counters(), time.monotonic()
    failed = False
    psutil.cpu_percent()
    while True:
        time.sleep(1 if check else config["interval"])
        metrics, old, started = collect(old, started)
        try:
            upload(config, metrics)
            if failed:
                print("Upload recovered", flush=True)
                failed = False
            if check:
                print("HTTPS and host token: OK (sample submitted)")
                return 0
        except urllib.error.HTTPError as exc:
            failed = True
            print("Upload failed: HTTP", exc.code, flush=True)
            if check:
                return 1
        except (OSError, ValueError, AttributeError, http.client.HTTPException) as exc:
            failed = True
            print("Upload failed:", type(exc).__name__, flush=True)
            if check:
                return 1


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
