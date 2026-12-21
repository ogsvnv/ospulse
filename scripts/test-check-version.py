"""Offline regression tests for check-version.py previous-ref handling."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CHECK_VERSION = ROOT / "scripts" / "check-version.py"

VERSION = "26.12.21.1"
UNREACHABLE = "a" * 40


def changelog(*versions):
    lines = ["# Изменения OSPulse", ""]
    for version in versions:
        lines += [f"## {version}", "", "- изменение", ""]
    lines += ["## Исторические выпуски до CalVer", ""]
    return "\n".join(lines)


class CheckVersionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name)
        (self.repo / "scripts").mkdir()
        shutil.copyfile(CHECK_VERSION, self.repo / "scripts" / "check-version.py")
        (self.repo / "VERSION").write_text(VERSION + "\n")
        for path in ("agent/ospulse_agent.py", "backend/config/version.py"):
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / path).write_text(f"VERSION = '{VERSION}'\n")
        (self.repo / "frontend").mkdir()
        (self.repo / "frontend" / "package.json").write_text('{"name": "ospulse-ui"}\n')
        (self.repo / "README.md").write_text("# OSPulse · CalVer\n")
        for dockerfile in ("backend/Dockerfile", "frontend/Dockerfile"):
            (self.repo / dockerfile).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / dockerfile).write_text(
                f"ARG OSPULSE_VERSION={VERSION}\n"
            )
        (self.repo / "CHANGELOG.md").write_text(changelog(VERSION))
        self.git("init", "-q", "--initial-branch=main")
        self.git("config", "user.name", "Check version test")
        self.git("config", "user.email", "check@example.invalid")
        self.git("add", ".")
        self.git("commit", "-qm", "base")

    def git(self, *args):
        return subprocess.check_output(
            ["git", *args], cwd=self.repo, text=True
        ).strip()

    def run_check(self, previous=None, *extra_args):
        env = dict(os.environ)
        env.pop("OSPULSE_PREVIOUS_REF", None)
        if previous is not None:
            env["OSPULSE_PREVIOUS_REF"] = previous
        return subprocess.run(
            [sys.executable, "scripts/check-version.py", *extra_args],
            cwd=self.repo,
            env=env,
            capture_output=True,
            text=True,
        )

    def commit_changelog(self, content, message):
        (self.repo / "CHANGELOG.md").write_text(content)
        self.git("add", ".")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def test_without_previous_ref(self):
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_unreachable_previous_ref_skips_with_warning(self):
        result = self.run_check(UNREACHABLE)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("WARNING", result.stdout)
        self.assertIn("unreachable", result.stdout)

    def test_previous_ref_without_changelog_skips_with_warning(self):
        content = (self.repo / "CHANGELOG.md").read_text()
        (self.repo / "CHANGELOG.md").unlink()
        self.git("add", ".")
        self.git("commit", "-qm", "remove changelog")
        ref = self.git("rev-parse", "HEAD")
        (self.repo / "CHANGELOG.md").write_text(content)
        result = self.run_check(ref)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("WARNING", result.stdout)

    def test_previous_ref_with_removed_release_fails(self):
        ref = self.commit_changelog(changelog(VERSION, "26.12.20.1"), "add release")
        (self.repo / "CHANGELOG.md").write_text(changelog(VERSION))
        result = self.run_check(ref)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Previous CalVer releases were removed", result.stderr)

    def test_previous_ref_with_same_releases_passes(self):
        self.git("commit", "-qm", "rewrite", "--allow-empty")
        ref = self.git("rev-parse", "HEAD")
        result = self.run_check(ref)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_check_tags_passes_when_every_tag_has_section(self):
        self.git("tag", "v" + VERSION)
        result = self.run_check(None, "--check-tags")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("have CHANGELOG sections", result.stdout)

    def test_check_tags_fails_for_tag_without_section(self):
        self.git("tag", "v26.12.20.1")
        result = self.run_check(None, "--check-tags")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("v26.12.20.1", result.stderr)
        self.assertIn("CHANGELOG section", result.stderr)

    def test_check_tags_ignores_non_calver_tags(self):
        self.git("tag", "v" + VERSION)
        self.git("tag", "vpre-calver-experiment")
        result = self.run_check(None, "--check-tags")
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()