"""Outbound-only website job client. Configuration belongs to the local operator."""

import http.client
import json
import threading
import time
import urllib.request
from pathlib import Path
from uuid import UUID
from website_probe import check_spec, execute, DOMAIN

POLICY = Path("/etc/ospulse/website-probe.json")


def allowed_hosts():
    try:
        data = json.loads(POLICY.read_text())
        hosts = data["hosts"]
        if (
            isinstance(hosts, list)
            and 1 <= len(hosts) <= 128
            and all(isinstance(h, str) and DOMAIN.fullmatch(h) for h in hosts)
        ):
            return hosts
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return []


def post(config, opener, path, data):
    req = urllib.request.Request(
        config["url"] + "/api/sites/agent/" + path + "/",
        json.dumps(data).encode(),
        {"Authorization": "Bearer " + config["token"], "Content-Type": "application/json"},
    )
    with opener.open(req, timeout=8) as r:
        return json.loads(r.read(16385))


def process(task, allowed):
    if set(task) != {"id", "lease", "expires", "spec"}:
        raise ValueError("job")
    UUID(task["id"])
    UUID(task["lease"])
    if type(task["expires"]) not in (int, float) or task["expires"] <= time.time():
        return None
    check_spec(task["spec"])
    return {"id": task["id"], "lease": task["lease"], "result": execute(task["spec"], allowed)}


def start(config, opener):
    stop = threading.Event()

    def work():
        while not stop.wait(2):
            allowed = allowed_hosts()
            if not allowed:
                continue
            try:
                task = post(config, opener, "claim", {})
                if task:
                    result = process(task, allowed)
                    if result:
                        post(config, opener, "result", result)
            except (OSError, ValueError, TypeError, KeyError, http.client.HTTPException):
                stop.wait(3)

    threading.Thread(target=work, daemon=True, name="website-probe").start()
    return stop


if __name__ == "__main__":
    import grp
    import os
    import sys
    import tempfile

    names = sys.argv[1].lower().split()
    if names == ["-"]:
        POLICY.unlink(missing_ok=True)
    else:
        if not 1 <= len(names) <= 128 or not all(DOMAIN.fullmatch(n) for n in names):
            raise SystemExit("Укажите полные доменные имена")
        with tempfile.NamedTemporaryFile(mode="w", dir=POLICY.parent, delete=False) as f:
            json.dump({"hosts": names}, f)
            os.fchown(f.fileno(), 0, grp.getgrnam("ospulse").gr_gid)
            os.fchmod(f.fileno(), 0o640)
        os.replace(f.name, POLICY)
