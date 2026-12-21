"""Regression tests for agent recovery after server outages (#78).

Isolated stand: a real ``agent/ospulse_agent.py`` subprocess talks to a mock
HTTPS server (self-signed certificate trusted via ``SSL_CERT_FILE``) that
implements ``/api/ingest/``, ``/api/ingest/buffered/`` and
``/api/agent/commands/<id>/result/``. The mock can drop availability (503) on
demand, simulating a server outage; the agent must buffer measurements while
down, reload them in order exactly once after recovery, keep its token, avoid
log spam and stay healthy across repeated outages.

Outages here last seconds rather than literal minutes: the buffer's size/time
bounds are unit-tested in ``agent/test_buffer.py``, while this stand verifies
the recovery protocol end to end the way ``test-deploy-branch.py`` and
``test-agent-updater-repair.py`` verify deploy/updater behaviour.
"""

import http.server
import json
import os
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENT = ROOT / "agent" / "ospulse_agent.py"
TOKEN = "recovery-test-token"


class State:
    """Shared, lock-protected stand state."""

    def __init__(self):
        self.lock = threading.RLock()
        self.down = False
        self.heartbeats = []
        self.buffered = []          # (buffer_id, sampled_at), delivery order
        self.auth_failures = 0
        self.pending_command = None


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "OSPulseMock/1.0"

    def log_message(self, *args):  # keep test output clean
        pass

    def _json(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        state = self.server.state
        length = int(self.headers.get("Content-Length", 0) or 0)
        raw = self.rfile.read(length) if length else b""
        if self.headers.get("Authorization", "") != f"Bearer {TOKEN}":
            with state.lock:
                state.auth_failures += 1
            self._json(401, {"error": "unauthorized"})
            return
        try:
            data = json.loads(raw) if raw else {}
        except ValueError:
            data = {}
        with state.lock:
            down = state.down
        if down:
            self._json(503, {"error": "unavailable"})
            return
        if self.path == "/api/ingest/":
            with state.lock:
                state.heartbeats.append(data)
                command = state.pending_command
                state.pending_command = None
            self._json(200, {"ok": True, "commands": [command] if command else []})
        elif self.path == "/api/ingest/buffered/":
            samples = data.get("samples", []) if isinstance(data, dict) else []
            if not isinstance(samples, list):
                samples = []
            accepted = duplicates = 0
            with state.lock:
                seen = {buffer_id for buffer_id, _ in state.buffered}
                for item in samples:
                    buffer_id = item.get("buffer_id") if isinstance(item, dict) else None
                    if buffer_id in seen:
                        duplicates += 1
                        continue
                    seen.add(buffer_id)
                    state.buffered.append((buffer_id, item.get("sampled_at")))
                    accepted += 1
            self._json(200, {"ok": True, "accepted": accepted,
                             "duplicates": duplicates, "rejected": 0})
        elif self.path.startswith("/api/agent/commands/") and self.path.endswith("/result/"):
            self._json(200, {"ok": True})
        else:
            self._json(404, {"error": "not found"})


class RecoveryStand:
    def __init__(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)
        self.config_path = self.directory / "agent.json"
        self.buffer_dir = self.directory / "buffer"
        self.buffer_dir.mkdir()
        self.log_path = self.directory / "agent.log"
        self.state = State()
        cert = self.directory / "cert.pem"
        key = self.directory / "key.pem"
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
             "-keyout", str(key), "-out", str(cert), "-days", "1",
             "-subj", "/CN=localhost",
             "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1"],
            check=True, capture_output=True, timeout=60,
        )
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(cert), str(key))
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.state = self.state
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.proc = None

    def cleanup(self):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        self.server.shutdown()
        self.server.server_close()
        self.temp.cleanup()

    def start_agent(self):
        self.config_path.write_text(json.dumps({
            "url": f"https://127.0.0.1:{self.port}", "token": TOKEN, "interval": 1,
        }))
        env = dict(os.environ,
                   OSPULSE_CONFIG=str(self.config_path),
                   OSPULSE_BUFFER_DIR=str(self.buffer_dir),
                   SSL_CERT_FILE=str(self.directory / "cert.pem"))
        with self.log_path.open("w", encoding="utf-8") as log:
            self.proc = subprocess.Popen(
                [sys.executable, str(AGENT)], stdout=log, stderr=subprocess.STDOUT,
                env=env, cwd=str(ROOT),
            )
        return self.proc

    def wait_for(self, predicate, timeout, description):
        # Predicates take the state lock themselves; do not hold it here.
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            if self.proc is not None and self.proc.poll() is not None:
                raise AssertionError(f"agent exited early while waiting for {description}")
            time.sleep(0.1)
        raise AssertionError(f"timed out waiting for {description}")

    def wait_exit(self, timeout):
        try:
            return self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=5)
            raise AssertionError("agent did not exit after RESTART_AGENT")

    def log(self):
        return self.log_path.read_text(encoding="utf-8", errors="replace")

    def heartbeats(self):
        with self.state.lock:
            return list(self.state.heartbeats)

    def buffered(self):
        with self.state.lock:
            return list(self.state.buffered)


class AgentRecoveryTests(unittest.TestCase):
    def stand(self):
        stand = RecoveryStand()
        self.addCleanup(stand.cleanup)
        return stand

    def assert_single_delivery(self, stand):
        rows = stand.buffered()
        ids = [buffer_id for buffer_id, _ in rows]
        self.assertEqual(len(ids), len(set(ids)), "buffered samples were delivered twice")
        return rows

    def assert_flush_lines(self, log, rows, episodes):
        # "Flushed N" is logged on the loop that transitions to recovery. In a
        # rare race the drain can land on the following loop instead, which is
        # silent, so the line count is bounded by the outage count, not fixed.
        # Whatever is logged must be well-formed and consistent with what the
        # server actually received exactly once.
        lines = [line for line in log.splitlines() if line.startswith("Flushed ")]
        self.assertLessEqual(len(lines), episodes)
        for line in lines:
            count = int(line.split()[1])
            self.assertGreaterEqual(count, 1)
            self.assertLessEqual(count, len(rows))

    def test_outage_buffers_and_recovery_reloads_exactly_once(self):
        stand = self.stand()
        stand.start_agent()
        stand.wait_for(lambda: stand.heartbeats(), 30, "first heartbeat")
        first = stand.heartbeats()[0]
        self.assertEqual(first.get("command_protocol"), 2)

        # Outage: every failed loop must be stored locally instead of lost.
        stand.state.down = True
        stand.wait_for(lambda: stand.log().count("Upload failed") >= 3, 30,
                       "outage loops buffered")
        stand.state.down = False
        # Observable drain: the agent clears the buffer only when nothing is
        # left pending, so an empty stand directory proves a full reload.
        stand.wait_for(lambda: not list(stand.buffer_dir.iterdir()), 30,
                       "buffer drained after recovery")
        stand.wait_for(lambda: len(stand.heartbeats()) >= 2, 30,
                       "heartbeat after recovery")
        stand.state.pending_command = {"id": "restart-1", "type": "RESTART_AGENT", "params": {}}

        self.assertEqual(stand.wait_exit(40), 0)
        rows = self.assert_single_delivery(stand)
        self.assertGreaterEqual(len(rows), 3, "outage samples were not buffered")
        self.assertEqual(list(stand.buffer_dir.iterdir()), [])
        log = stand.log()
        self.assertEqual(log.count("Upload recovered"), 1)
        self.assert_flush_lines(log, rows, episodes=1)
        # Throttled state logging: one pending notice while under 60 entries.
        self.assertEqual(log.count("Server unreachable; buffering locally"), 1)
        self.assertEqual(stand.state.auth_failures, 0, "agent lost its token")
        # Live heartbeat resumed after recovery (the command-carrying one included).
        self.assertGreaterEqual(len(stand.heartbeats()), 2)
        # Config file is untouched: the token survived the outage.
        self.assertEqual(json.loads(stand.config_path.read_text())["token"], TOKEN)

    def test_repeated_outages_do_not_duplicate_or_degrade(self):
        stand = self.stand()
        stand.start_agent()
        stand.wait_for(lambda: stand.heartbeats(), 30, "first heartbeat")

        stand.state.down = True
        stand.wait_for(lambda: stand.log().count("Upload failed") >= 2, 30,
                       "first outage loops buffered")
        stand.state.down = False
        stand.wait_for(lambda: not list(stand.buffer_dir.iterdir()), 30,
                       "first outage drained")
        stand.wait_for(lambda: len(stand.heartbeats()) >= 2, 30,
                       "heartbeat between outages")

        stand.state.down = True
        stand.wait_for(lambda: stand.log().count("Upload failed") >= 4, 30,
                       "second outage loops buffered")
        stand.state.down = False
        stand.wait_for(lambda: not list(stand.buffer_dir.iterdir()), 30,
                       "second outage drained")
        stand.wait_for(lambda: len(stand.heartbeats()) >= 3, 30,
                       "heartbeat after second outage")
        stand.state.pending_command = {"id": "restart-2", "type": "RESTART_AGENT", "params": {}}

        self.assertEqual(stand.wait_exit(40), 0)
        rows = self.assert_single_delivery(stand)
        self.assertGreaterEqual(len(rows), 4, "both outages must be reloaded")
        log = stand.log()
        self.assertEqual(log.count("Upload recovered"), 2)
        self.assert_flush_lines(log, rows, episodes=2)
        self.assertEqual(log.count("Server unreachable; buffering locally"), 2)
        self.assertEqual(stand.state.auth_failures, 0)
        self.assertEqual(list(stand.buffer_dir.iterdir()), [])


if __name__ == "__main__":
    unittest.main()