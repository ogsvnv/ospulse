"""Bounded HTTP availability probe shared by the server and Linux agent."""

import os
import errno
import http.client
import ipaddress
import json
import re
import signal
import socket
import ssl
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urljoin, urlsplit

BODY_LIMIT = 65536
TOOLS = ("http", "dns", "tcp", "ssl", "headers", "ping", "traceroute")
PHASES = ("dns", "tcp", "tls", "ttfb", "read")
ERRORS = {
    "dns_failed",
    "connect_timeout",
    "connection_refused",
    "network_unreachable",
    "tls_expired",
    "tls_invalid",
    "http_unexpected",
    "response_timeout",
    "content_mismatch",
    "redirect_error",
    "policy_blocked",
    "probe_offline",
    "probe_timeout",
    "result_stale",
    "collector_error",
    "tool_unavailable",
}
UNKNOWN = {
    "policy_blocked",
    "probe_offline",
    "probe_timeout",
    "result_stale",
    "collector_error",
    "tool_unavailable",
}
DOMAIN = re.compile(
    r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?$"
)
BLOCKED_NETS = tuple(
    map(
        ipaddress.ip_network,
        (
            "192.0.0.0/24",
            "192.88.99.0/24",
            "168.63.129.16/32",
            "100.64.0.0/10",
            "64:ff9b::/96",
            "64:ff9b:1::/48",
            "2001::/23",
            "2002::/16",
        ),
    )
)


class Failure(ValueError):
    pass


def public_ip(value):
    ip = ipaddress.ip_address(value)
    if (
        not ip.is_global
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_loopback
        or ip.is_link_local
        or "%" in str(ip)
        or getattr(ip, "ipv4_mapped", None)
        or any(ip in net for net in BLOCKED_NETS)
    ):
        raise Failure("policy_blocked")
    return str(ip)


def parse_target(url):
    if (
        not isinstance(url, str)
        or not url.isascii()
        or len(url) > 1024
        or any(c.isspace() or ord(c) < 33 or ord(c) == 127 for c in url)
        or any(c in url for c in ("\\", "@", "#", "?"))
    ):
        raise Failure("policy_blocked")
    p = urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname or p.port == 0:
        raise Failure("policy_blocked")
    authority = "[" + p.hostname + "]" if ":" in p.hostname else p.hostname
    if p.port:
        authority += ":" + str(p.port)
    if p.netloc.lower() != authority or p.hostname in (
        "metadata.google.internal",
        "metadata.packet.net",
    ):
        raise Failure("policy_blocked")
    if not DOMAIN.fullmatch(p.hostname):
        public_ip(p.hostname)
    if p.hostname.endswith((".internal", ".local", ".localhost", ".home.arpa")):
        raise Failure("policy_blocked")
    return p


def local_origins():
    origins = []
    for value in os.getenv("OSPULSE_WEBSITE_ORIGINS", "").split(",")[:64]:
        try:
            p = parse_target(value.strip())
            if not p.path and p.port and p.port not in (80, 443):
                origins.append(p.scheme + "://" + p.netloc.lower())
        except ValueError:
            continue
    return origins


def target(url):
    p = parse_target(url)
    if p.port not in (None, 80, 443) and p.scheme + "://" + p.netloc.lower() not in local_origins():
        raise Failure("policy_blocked")
    return p


def check_spec(spec):
    if not isinstance(spec, dict) or set(spec) != {
        "url",
        "timeout",
        "codes",
        "redirects",
        "text",
        "tool",
    }:
        raise Failure("policy_blocked")
    parse_target(spec["url"])
    if (
        type(spec["timeout"]) is not int
        or not 1 <= spec["timeout"] <= 25
        or type(spec["redirects"]) is not int
        or not 0 <= spec["redirects"] <= 4
        or not isinstance(spec["text"], str)
        or len(spec["text"]) > 256
        or spec["tool"] not in TOOLS
    ):
        raise Failure("policy_blocked")
    ranges = spec["codes"]
    if (
        not isinstance(ranges, list)
        or not 1 <= len(ranges) <= 16
        or any(
            not isinstance(r, list)
            or len(r) != 2
            or any(type(n) is not int for n in r)
            or not 100 <= r[0] <= r[1] <= 599
            for r in ranges
        )
    ):
        raise Failure("policy_blocked")


def elapsed(start):
    return round((time.monotonic() - start) * 1000, 2)


def resolve(host, port, info=None):
    # Absolute DNS names avoid search-suffix expansion. Connect using numeric addresses only.
    name = host + "." if DOMAIN.fullmatch(host) else host
    rows = socket.getaddrinfo(name, port, type=socket.SOCK_STREAM, flags=socket.AI_CANONNAME)
    if info is not None:
        canonical = next((r[3].rstrip(".").lower() for r in rows if r[3]), "")
        if canonical != host and DOMAIN.fullmatch(canonical):
            info["canonical"] = canonical
    ips = list(dict.fromkeys(public_ip(row[4][0]) for row in rows))
    if not ips or len(ips) > 32:
        raise Failure("dns_failed")
    return ips


def route_check(tool, dest, timeout):
    import shutil

    binary = shutil.which(tool)
    if not binary:
        raise Failure("tool_unavailable")
    args = (
        ["-n", "-c", "1", "-W", str(timeout)]
        if tool == "ping"
        else ["-I", "-n", "-m", "6", "-q", "1", "-w", "1"]
    )
    p = subprocess.run([binary, *args, dest], capture_output=True, timeout=timeout)
    if p.returncode and (not p.stdout or b"permitted" in p.stderr.lower()):
        raise Failure("tool_unavailable")
    if tool == "ping" and p.returncode:
        raise Failure("response_timeout")
    # Never relay raw command output or private intermediate hops.
    hops = []
    for token in p.stdout[:4096].decode("ascii", "ignore").split():
        try:
            ip = public_ip(token)
        except ValueError:
            continue
        if ip not in hops:
            hops.append(ip)
    return hops[:8]


def safe_headers(headers):
    result = {}
    for key, pattern in {
        "Content-Type": r"[a-z0-9.+-]{1,48}/[a-z0-9.+-]{1,48}",
        "Content-Length": r"[0-9]{1,18}",
        "Strict-Transport-Security": r"max-age=[0-9]{1,12}",
        "Cache-Control": r"(?:no-cache|no-store|private|public|max-age=[0-9]{1,12})",
    }.items():
        value = str(headers.get(key, "")).split(";")[0].split(",")[0].lower().strip()
        if re.fullmatch(pattern, value):
            result[key] = value
    return result


def run(spec, allowed):
    result = {"error": "", "http": None, "ms": None, "hops": []}
    start = time.monotonic()
    result["actual_start"] = time.time()
    stage = "dns"
    try:
        check_spec(spec)
        current = spec["url"]
        for index in range(spec["redirects"] + 1):
            p = target(current)
            if allowed is not None and p.hostname not in allowed:
                raise Failure("policy_blocked")
            port = p.port or (443 if p.scheme == "https" else 80)
            hop = {"origin": p.scheme + "://" + p.netloc, "phases": {}, "ips": []}
            result["hops"].append(hop)
            stage = "dns"
            t = time.monotonic()
            ips = resolve(p.hostname, port, hop)
            hop["ips"] = ips[:8]
            hop["phases"]["dns"] = elapsed(t)
            tool = spec["tool"]
            if tool == "dns":
                break
            if tool in ("ping", "traceroute"):
                hop["route"] = route_check(tool, ips[0], spec["timeout"])
                break
            stage = "tcp"
            t = time.monotonic()
            # Use the exact validated address with no second resolution.
            addr = ips[0]
            family = socket.AF_INET6 if ":" in addr else socket.AF_INET
            with socket.socket(family, socket.SOCK_STREAM) as raw:
                raw.settimeout(spec["timeout"])
                raw.connect((addr, port))
                if public_ip(raw.getpeername()[0]) != addr:
                    raise Failure("policy_blocked")
                hop["peer"] = addr
                hop["phases"]["tcp"] = elapsed(t)
                if tool == "tcp":
                    break
                conn = raw
                try:
                    if p.scheme == "https":
                        stage = "tls"
                        t = time.monotonic()
                        conn = ssl.create_default_context().wrap_socket(
                            raw, server_hostname=p.hostname
                        )
                        hop["phases"]["tls"] = elapsed(t)
                        cert = conn.getpeercert()
                        hop["tls_until"] = int(ssl.cert_time_to_seconds(cert["notAfter"]))
                        hop["issuer"] = next(
                            (
                                v[:100]
                                for group in cert["issuer"]
                                for k, v in group
                                if k == "organizationName"
                            ),
                            "",
                        )
                    if tool == "ssl":
                        if conn is raw:
                            raise Failure("tool_unavailable")
                        break
                    stage = "http"
                    path = p.path or "/"
                    conn.sendall(
                        (
                            f"GET {path} HTTP/1.1\r\nHost: {p.netloc}\r\nAccept-Encoding: identity\r\nConnection: close\r\n\r\n"
                        ).encode("ascii")
                    )
                    t = time.monotonic()
                    # HTTPResponse consumes headers together. Record true first byte via
                    # a buffered reader shared with the parser (also works on TLS).
                    with conn.makefile("rb") as stream:
                        if not stream.peek(1):
                            raise Failure("response_timeout")
                        hop["phases"]["ttfb"] = elapsed(t)

                        class BufferedSocket:
                            def makefile(self, mode):
                                return stream

                        with http.client.HTTPResponse(BufferedSocket()) as resp:
                            resp.begin()
                            result["http"] = hop["http"] = resp.status
                            if resp.status in (301, 302, 303, 307, 308) and spec["redirects"]:
                                location = resp.getheader("Location")
                                if not location or index == spec["redirects"]:
                                    raise Failure("redirect_error")
                                current = urljoin(current, location)
                                continue
                            if tool == "headers":
                                hop["headers"] = safe_headers(resp.headers)
                            if not any(a <= resp.status <= b for a, b in spec["codes"]):
                                raise Failure("http_unexpected")
                            t = time.monotonic()
                            body = resp.read(BODY_LIMIT)
                            hop["phases"]["read"] = elapsed(t)
                            if spec["text"]:
                                hop["matched"] = spec["text"].encode() in body
                                if not hop["matched"]:
                                    raise Failure("content_mismatch")
                            break
                finally:
                    if conn is not raw:
                        conn.close()
    except Failure as exc:
        result["error"] = str(exc)
    except ssl.SSLCertVerificationError as exc:
        result["error"] = "tls_expired" if exc.verify_code == 10 else "tls_invalid"
    except ssl.SSLError:
        result["error"] = "tls_invalid"
    except socket.gaierror:
        result["error"] = "dns_failed"
    except ConnectionRefusedError:
        result["error"] = "connection_refused"
    except (TimeoutError, subprocess.TimeoutExpired):
        result["error"] = {"dns": "dns_failed", "tcp": "connect_timeout"}.get(
            stage, "response_timeout"
        )
    except (ValueError, UnicodeError):
        result["error"] = "policy_blocked"
    except (OSError, http.client.HTTPException) as exc:
        result["error"] = (
            "network_unreachable"
            if getattr(exc, "errno", None) in (errno.ENETUNREACH, errno.EHOSTUNREACH)
            else "response_timeout"
        )
    result["actual_end"] = time.time()
    result["ms"] = elapsed(start)
    return result


def execute(spec, allowed):
    """The parent enforces a wall-clock budget even for libc DNS or a trickling peer."""
    check_spec(spec)
    try:
        proc = subprocess.run(
            [sys.executable, "-I", str(Path(__file__).resolve())],
            input=json.dumps([spec, allowed]),
            text=True,
            capture_output=True,
            timeout=spec["timeout"] + 0.4,
            check=True,
        )
        return json.loads(proc.stdout)
    except subprocess.TimeoutExpired:
        return {"error": "response_timeout", "ms": spec["timeout"] * 1000, "http": None, "hops": []}
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"error": "collector_error", "ms": None, "http": None, "hops": []}


if __name__ == "__main__":
    spec, allowed = json.loads(sys.stdin.read(16384))
    check_spec(spec)

    def deadline(signum, frame):
        raise TimeoutError

    signal.signal(signal.SIGALRM, deadline)
    signal.setitimer(signal.ITIMER_REAL, spec["timeout"])
    try:
        measured = run(spec, allowed)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
    print(json.dumps(measured))
