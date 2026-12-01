"""Outbound-only website job client. Configuration belongs to the local operator."""

import http.client
import json
import os
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from uuid import UUID
from website_probe import check_spec, execute, DOMAIN, public_ip, local_origins, target, Failure

POLICY = Path("/etc/ospulse/website-probe.json")


def valid_host(host):
    if not isinstance(host, str):
        return False
    if DOMAIN.fullmatch(host):
        return True
    try:
        return public_ip(host) == host
    except ValueError:
        return False


def advertised_origins(mode, hosts):
    from urllib.parse import urlsplit
    return [origin for origin in local_origins() if enabled(mode)
            and (hosts is None or urlsplit(origin).hostname in hosts)]


def read_policy(path=None):
    """Return mode and allowed hosts; malformed policies always fail closed."""
    path = POLICY if path is None else path
    try:
        with path.open("rb") as stream:
            raw = stream.read(32769)
        if len(raw) > 32768:
            raise ValueError("policy size")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("policy object")
        mode = data.get("mode", "allowlist")
        if mode in ("public", "disabled") and set(data) == {"mode"}:
            return mode, None if mode == "public" else []
        if mode == "allowlist" and set(data) in ({"hosts"}, {"mode", "hosts"}):
            hosts = data["hosts"]
            if (isinstance(hosts, list) and 1 <= len(hosts) <= 128
                    and all(valid_host(h) for h in hosts)):
                return mode, hosts
    except FileNotFoundError:
        return "disabled", []
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return "invalid", []


def enabled(mode):
    return mode in ("public", "allowlist")


def parse_policy(value):
    names = value.lower().split()
    if names in (["-"], ["disabled"]):
        return {"mode": "disabled"}
    if names == ["public"]:
        return {"mode": "public"}
    if not 1 <= len(names) <= 128 or not all(valid_host(n) for n in names):
        raise ValueError("Укажите public, - или полные доменные имена")
    return {"mode": "allowlist", "hosts": list(dict.fromkeys(names))}


def write_policy(data, gid, path=None):
    """Called only by the local root management commands."""
    path = POLICY if path is None else path
    fd, tmp = tempfile.mkstemp(prefix=".website-probe-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(data, stream)
            stream.write("\n")
            os.fchown(stream.fileno(), 0, gid)
            os.fchmod(stream.fileno(), 0o640)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def ensure_default_policy(gid, path=None):
    """Explicit enable-all authorizes public mode only if no policy exists."""
    path = POLICY if path is None else path
    if not os.path.lexists(path):
        write_policy({"mode": "public"}, gid, path)
    return read_policy(path)[0]


def policy_display():
    mode, hosts = read_policy()
    if mode == "allowlist":
        return " ".join(hosts)
    return "public" if mode == "public" else "-"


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
    try:
        target(task["spec"]["url"])
    except Failure:
        return {"id": task["id"], "lease": task["lease"],
                "result": {"error": "policy_blocked", "http": None, "ms": None, "hops": []}}
    # Broad public mode is for bounded website checks, not route diagnostics.
    if allowed == [] or (allowed is None and task["spec"]["tool"] in ("ping", "traceroute")):
        result = {"error": "policy_blocked", "http": None, "ms": None, "hops": []}
    else:
        result = execute(task["spec"], allowed)
    return {"id": task["id"], "lease": task["lease"], "result": result}


def start(config, opener):
    stop = threading.Event()

    def work():
        while not stop.wait(2):
            mode, allowed = read_policy()
            if not enabled(mode):
                continue
            try:
                task = post(config, opener, "claim", {})
                if task:
                    # Re-read after claiming in case the local operator disabled it.
                    mode, allowed = read_policy()
                    result = process(task, allowed if enabled(mode) else [])
                    if result:
                        post(config, opener, "result", result)
            except (OSError, ValueError, TypeError, KeyError, http.client.HTTPException):
                stop.wait(3)

    threading.Thread(target=work, daemon=True, name="website-probe").start()
    return stop


if __name__ == "__main__":
    import grp
    import sys

    if os.geteuid() != 0:
        raise SystemExit("Требуются права root")
    if len(sys.argv) != 2:
        raise SystemExit("Укажите режим проверки")
    if sys.argv[1] == "--show-policy":
        print(policy_display())
    else:
        try:
            write_policy(parse_policy(sys.argv[1]), grp.getgrnam("ospulse").gr_gid)
        except (ValueError, OSError, KeyError):
            raise SystemExit("Не удалось сохранить политику проверки сайтов")
