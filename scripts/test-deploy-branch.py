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
        self.git("switch", "-qc", "feature/redesign")
        (self.repo / "backend" / "marker").write_text("redesign")
        self.git("commit", "-qam", "redesign")
        self.feature = self.git("rev-parse", "HEAD").strip()
        self.git("push", "-q", "origin", "feature/redesign")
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
        selected = "main"
        for index, arg in enumerate(args[:-1]):
            if arg == "--branch":
                selected = args[index + 1]
        result_env["DEPLOY_TEST_SHA"] = self.stable if selected == "main" else self.feature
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

    def test_default_main_from_feature_checkout(self):
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn(self.stable, result.stdout)
        self.assertIn("26.12.10.1", result.stdout)
        log = self.log.read_text()
        self.assertIn("OSPULSE_VERSION=26.12.10.1", log)
        self.assertIn("stable", log)
        self.assertEqual(self.git("branch", "--show-current").strip(), "feature/redesign")
        self.assertEqual(self.git("rev-parse", "HEAD").strip(), self.feature)

    def test_explicit_feature_from_main(self):
        self.git("switch", "-q", "main")
        result = self.deploy("--branch", "feature/redesign")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn(self.feature, result.stdout)
        self.assertIn("redesign", self.log.read_text())
        self.assertEqual(self.git("rev-parse", "HEAD").strip(), self.stable)

    def test_build_only_does_not_create_remote_tags(self):
        before = self.remote_tags()
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.remote_tags(), before)
        self.assertIn("режим build-only", result.stdout)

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
        result = self.deploy("--branch", "feature/redesign")
        self.assertNotEqual(result.returncode, 0, result.stdout)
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
