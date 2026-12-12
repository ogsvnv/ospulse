"""Offline regression tests for deploy.sh branch and CalVer behavior."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from calcver import next_version


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "deploy.sh"
CALCVER = ROOT / "scripts" / "calcver.py"


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / "source"
        self.repo.mkdir()
        self.remote = self.root / "origin.git"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.log = self.root / "docker.log"
        self.env = dict(
            os.environ,
            PATH=str(self.bin) + ":" + os.environ["PATH"],
            DEPLOY_TEST_LOG=str(self.log),
            OSPULSE_CALVER_DATE="26.12.10",
        )
        self.git("init", "-q", "--initial-branch=main")
        self.git("config", "user.name", "Deploy test")
        self.git("config", "user.email", "deploy@example.invalid")
        shutil.copyfile(SOURCE, self.repo / "deploy.sh")
        (self.repo / "scripts").mkdir()
        shutil.copyfile(CALCVER, self.repo / "scripts" / "calcver.py")
        (self.repo / "scripts" / "install-local-release.sh").write_text(
            "#!/usr/bin/env bash\n"
        )
        for file in ("install-server.sh", "install-agent.sh"):
            (self.repo / file).write_text("#!/usr/bin/env bash\n")
        for folder in ("backend", "frontend", "agent"):
            (self.repo / folder).mkdir()
        (self.repo / "agent" / "apply-update.sh").write_text("#!/usr/bin/env bash\n")
        (self.repo / "backend" / "marker").write_text("stable")
        self.git("add", ".")
        self.git("commit", "-qm", "stable")
        self.stable = self.git("rev-parse", "HEAD").strip()
        self.git("clone", "-q", "--bare", ".", str(self.remote))
        self.git("remote", "add", "origin", str(self.remote))
        self.git("push", "-q", "origin", "main")
        self.git("branch", "--set-upstream-to=origin/main", "main")
        self.git("switch", "-qc", "feature/redesign")
        (self.repo / "backend" / "marker").write_text("redesign")
        self.git("commit", "-qam", "redesign")
        self.feature = self.git("rev-parse", "HEAD").strip()
        self.git("push", "-q", "origin", "feature/redesign")
        self.git("switch", "-q", "main")
        self.fake(
            "ssh",
            '#!/bin/sh\necho "SSH MUST NOT RUN" >&2\nexit 99\n',
        )
        self.fake(
            "docker",
            '''#!/usr/bin/env bash
set -eu
case "$1" in
  info) echo x86_64 ;;
  build)
    printf '%s\\n' "$*" >> "$DEPLOY_TEST_LOG"
    context="${@: -1}"
    if [[ -f "$context/marker" ]]; then
      cat "$context/marker" >> "$DEPLOY_TEST_LOG"
      printf '\\n' >> "$DEPLOY_TEST_LOG"
    fi
    ;;
  run) exit 0 ;;
  image)
    case "$4" in
      --format)
        if [[ "$5" == *revision* ]]; then
          printf '%s\\n' "$DEPLOY_TEST_SHA"
        elif [[ "$5" == *version* ]]; then
          printf '%s\\n' "$DEPLOY_TEST_VERSION"
        else
          printf 'sha256:%064d\\n' 0
        fi
        ;;
      *) exit 98 ;;
    esac
    ;;
  *) exit 98 ;;
esac
''',
        )

    def fake(self, name, content):
        path = self.bin / name
        path.write_text(content)
        path.chmod(0o755)

    def git(self, *args):
        return subprocess.check_output(
            ["git", *args], cwd=self.repo, text=True, stderr=subprocess.STDOUT
        )

    def remote_tags(self):
        return self.git("ls-remote", "--refs", "--tags", "origin")

    def expected_version(self):
        refs = [line.split()[1] for line in self.remote_tags().splitlines()]
        return next_version("26.12.10", refs)

    def deploy(self, *args):
        result_env = dict(self.env)
        result_env["DEPLOY_TEST_SHA"] = self.git("rev-parse", "origin/main").strip()
        result_env["DEPLOY_TEST_VERSION"] = self.expected_version()
        return subprocess.run(
            ["bash", "deploy.sh", "--build-only", *args],
            cwd=self.repo,
            env=result_env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=30,
        )

    def test_non_main_checkout_switches_to_main_before_build(self):
        self.git("switch", "-q", "feature/redesign")
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("Переключение feature/redesign -> main", result.stdout)
        self.assertIn("stable", self.log.read_text())

    def test_explicit_feature_branch_is_rejected(self):
        result = self.deploy("--branch", "feature/redesign")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertFalse(self.log.exists())

    def test_build_only_does_not_create_remote_tags(self):
        before = self.remote_tags()
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.remote_tags(), before)
        self.assertIn("Режим build-only", result.stdout)

    def test_sequence_includes_existing_and_reserved_tags(self):
        self.git(
            "push", "-q", "origin",
            f"{self.stable}:refs/tags/v26.12.10.1",
        )
        self.git(
            "push", "-q", "origin",
            f"{self.stable}:refs/tags/deploy-reservation-26.12.10.3",
        )
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("26.12.10.4", result.stdout)
        self.assertIn("OSPULSE_VERSION=26.12.10.4", self.log.read_text())

    def test_dirty_checkout_rejected(self):
        (self.repo / "backend" / "marker").write_text("uncommitted")
        result = self.deploy()
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("Рабочая копия должна быть чистой", result.stdout)
        self.assertFalse(self.log.exists())

    def test_fast_forward_pull_updates_main_before_build(self):
        (self.repo / "backend" / "marker").write_text("upstream")
        self.git("commit", "-qam", "upstream change")
        self.git("push", "-q", "origin", "main")
        self.git("reset", "--hard", self.stable)
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("fast-forward pull", result.stdout)
        self.assertEqual(self.git("rev-parse", "HEAD").strip(), self.git("rev-parse", "origin/main").strip())
        self.assertIn("upstream", self.log.read_text())

    def test_ahead_main_is_rejected(self):
        (self.repo / "backend" / "marker").write_text("local")
        self.git("commit", "-qam", "local-only")
        result = self.deploy()
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("опережает origin/main", result.stdout)
        self.assertFalse(self.log.exists())

    def test_diverged_main_is_rejected(self):
        (self.repo / "backend" / "marker").write_text("remote")
        self.git("commit", "-qam", "remote-only")
        self.git("push", "-q", "origin", "main")
        self.git("reset", "--hard", self.stable)
        (self.repo / "backend" / "marker").write_text("local")
        self.git("commit", "-qam", "local-only")
        result = self.deploy()
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("опережает origin/main", result.stdout)
        self.assertFalse(self.log.exists())

    def test_invalid_missing_and_nonbranch_refs_rejected(self):
        self.git("tag", "tag-only")
        self.git("push", "-q", "origin", "tag-only")
        for name in ("bad:ref", "missing", "tag-only", "--host"):
            with self.subTest(name=name):
                result = self.deploy("--branch", name)
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertFalse(self.log.exists())


if __name__ == "__main__":
    unittest.main()
