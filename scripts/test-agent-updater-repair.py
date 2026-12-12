"""Regression tests for the SSH-based agent updater recovery helper."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "repair-agent-updaters.sh"


class AgentUpdaterRepairTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.bin = Path(self.temp.name)
        self.log = self.bin / "ssh.log"
        ssh = self.bin / "ssh"
        ssh.write_text(
            "#!/usr/bin/env bash\n"
            "printf '%s\\n' \"$*\" >> \"$SSH_TEST_LOG\"\n"
            "[[ \"$*\" != *gamma-8* ]]\n"
        )
        ssh.chmod(0o755)
        self.env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", SSH_TEST_LOG=str(self.log))

    def run_script(self, *args):
        return subprocess.run(
            ["bash", str(SCRIPT), *args], capture_output=True, text=True,
            env=self.env, timeout=5,
        )

    def test_dry_run_never_connects(self):
        result = self.run_script("--dry-run", "gamma-7", "gamma-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.log.exists())
        self.assertIn("gamma-7", result.stdout)

    def test_repairs_all_hosts_and_returns_failure_summary(self):
        result = self.run_script("gamma-7", "gamma-8")
        self.assertEqual(result.returncode, 1)
        self.assertIn("1 succeeded, 1 failed", result.stdout)
        calls = self.log.read_text().splitlines()
        self.assertEqual(len(calls), 2)
        self.assertIn("sudo /usr/local/bin/ospulse-agent --update", calls[0])

    def test_requires_at_least_one_host(self):
        result = self.run_script()
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
