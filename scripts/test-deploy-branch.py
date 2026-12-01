"""Offline regression tests for deploy.sh's branch selection.

Use an isolated local Git remote and fake Docker/SSH. Never build real images
or connect to a server in these tests.
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SOURCE = Path(__file__).resolve().parents[1] / "deploy.sh"


class BranchDeploymentTests(unittest.TestCase):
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
        self.env = dict(os.environ, PATH=str(self.bin) + ":" + os.environ["PATH"],
                        DEPLOY_TEST_LOG=str(self.log))
        self.git("init", "-q", "--initial-branch=main")
        self.git("config", "user.name", "Deploy test")
        self.git("config", "user.email", "deploy@example.invalid")
        shutil.copyfile(SOURCE, self.repo / "deploy.sh")
        for file in ("install-server.sh", "install-agent.sh"):
            (self.repo / file).write_text("#!/usr/bin/env bash\n")
        for folder in ("backend", "frontend"):
            (self.repo / folder).mkdir()
        (self.repo / "backend/marker").write_text("stable")
        self.git("add", ".")
        self.git("commit", "-qm", "stable")
        self.stable = self.git("rev-parse", "HEAD").strip()
        self.git("clone", "-q", "--bare", ".", str(self.remote))
        self.git("remote", "add", "origin", str(self.remote))
        self.git("switch", "-qc", "feature/redesign")
        (self.repo / "backend/marker").write_text("redesign")
        self.git("commit", "-qam", "redesign")
        self.feature = self.git("rev-parse", "HEAD").strip()
        self.git("push", "-q", "origin", "feature/redesign")
        self.fake("ssh", '#!/bin/sh\necho "SSH MUST NOT RUN" >&2\nexit 99\n')
        self.fake("docker", '''#!/usr/bin/env bash
set -eu
case "$1" in
  info) echo x86_64 ;;
  build)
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
          printf '%s\\n' "${3##*local-sha-}"
        else
          printf 'sha256:%064d\\n' 0
        fi
        ;;
      *) exit 98 ;;
    esac
    ;;
  *) exit 98 ;;
esac
''')

    def fake(self, name, content):
        path = self.bin / name
        path.write_text(content)
        path.chmod(0o755)

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, text=True,
                                       stderr=subprocess.STDOUT)

    def deploy(self, *args):
        return subprocess.run(["bash", "deploy.sh", "--build-only", *args],
                              cwd=self.repo, env=self.env, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              timeout=30)

    def test_default_main_from_feature_checkout(self):
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn(self.stable, result.stdout)
        self.assertEqual(self.log.read_text().strip(), "stable")
        self.assertEqual(self.git("branch", "--show-current").strip(), "feature/redesign")
        self.assertEqual(self.git("rev-parse", "HEAD").strip(), self.feature)

    def test_explicit_feature_from_main(self):
        self.git("switch", "-q", "main")
        result = self.deploy("--branch", "feature/redesign")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn(self.feature, result.stdout)
        self.assertEqual(self.log.read_text().strip(), "redesign")
        self.assertEqual(self.git("rev-parse", "HEAD").strip(), self.stable)

    def test_dirty_checkout_rejected(self):
        (self.repo / "backend/marker").write_text("uncommitted")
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
