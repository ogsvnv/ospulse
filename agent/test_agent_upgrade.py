import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from module_admin import select_services, write_config, enable_all

ROOT = Path(__file__).resolve().parents[1]


class UpgradeTests(unittest.TestCase):
    def test_update_helper_treats_release_tag_as_version_authority(self):
        source = (ROOT / "agent" / "ospulse-agent-update.sh").read_text()
        self.assertIn('git clone --quiet --depth 1 --branch "v$version"', source)
        self.assertIn('git -C "$tmp/src" rev-parse --verify "refs/tags/$source_ref^{commit}"', source)
        self.assertIn("git -C \"$tmp/src\" rev-parse --verify 'HEAD^{commit}'", source)
        self.assertNotIn('describe --tags --exact-match', source)
        self.assertIn("server release cadence rather than the agent release cadence", source)
        self.assertNotIn("Requested version does not match the source revision", source)

    def test_agent_service_can_write_only_to_update_request_directory(self):
        unit = (ROOT / "agent" / "ospulse-agent.service").read_text()
        self.assertIn("ProtectSystem=strict", unit)
        self.assertIn("ReadWritePaths=/run/ospulse-agent-update", unit)

    def installer_function(self):
        source = (ROOT / "install-agent.sh").read_text()
        return source[source.index("install_agent(){"):source.index("\nenable_all_modules(){")]

    @staticmethod
    def fake_git():
        return r'''
git(){
    if [[ "$1" == ls-remote ]]; then
        printf '%s' "$TEST_TAG_OUTPUT"
        return 0
    fi
    if [[ "$1" == clone ]]; then
        local dest="${@: -1}"
        mkdir -p "$dest/agent"
        printf '26.12.11.3\n' > "$dest/VERSION"
        printf '%s\n' '#!/bin/bash' 'echo "NEW_INSTALLER:$1:$2"' 'exit "${TEST_HELPER_RC:-0}"' > "$dest/agent/apply-update.sh"
        return 0
    fi
    return 2
}
installed(){ return 0; }
repo=unused
'''

    def run_installer(self, tag_output, rc=0):
        script = (
            "set -euo pipefail\n" + self.fake_git() + self.installer_function()
            + "\ninstall_agent update"
        )
        env = dict(os.environ, TEST_TAG_OUTPUT=tag_output, TEST_HELPER_RC=str(rc))
        return subprocess.run(
            ["bash", "-c", script], capture_output=True, text=True,
            env=env, timeout=10
        )

    def test_update_uses_latest_calver_tag(self):
        tags = (
            "abc123\trefs/tags/v26.12.09.8\n"
            "def456\trefs/tags/v26.12.10.1\n"
        )
        result = self.run_installer(tags)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("NEW_INSTALLER:update:26.12.10.1", result.stdout)

    def test_first_update_without_calver_tag_uses_calver_fallback(self):
        result = self.run_installer("")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("NEW_INSTALLER:update:26.12.11.3", result.stdout)

    def test_updater_error_is_propagated(self):
        result = self.run_installer("abc123\trefs/tags/v26.12.10.1\n", rc=17)
        self.assertEqual(result.returncode, 17, result.stderr)

    def test_auto_selection_preserves_existing_and_limits(self):
        selected = select_services(["custom.service"], ["ssh.service", "nginx.service", "--bad.service"] + [f"x{i}.service" for i in range(30)])
        self.assertEqual(selected[:3], ["custom.service", "nginx.service", "ssh.service"])
        self.assertEqual(len(selected), 16)
        self.assertNotIn("--bad.service", selected)
        self.assertEqual(select_services([], []), ["ospulse-agent.service"])

    def test_atomic_module_config(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "modules.json"
            with patch("module_admin.os.chown"):
                write_config(path, ["nginx.service"], 1000)
            self.assertEqual(json.loads(path.read_text()), {"docker": True, "systemd": ["nginx.service"], "temperatures": True, "ssh": True, "smart": True, "updates": True, "power": True})
            self.assertEqual(path.stat().st_mode & 0o777, 0o640)
            self.assertEqual(list(path.parent.iterdir()), [path])

    @patch("module_admin.shutil.which", return_value=None)
    @patch("module_admin.ensure_default_policy", return_value="public")
    @patch("module_admin.subprocess.run")
    @patch("module_admin.os.access", return_value=False)
    @patch("module_admin.write_config")
    @patch("module_admin.grp.getgrnam")
    @patch("module_admin.discover_services", return_value=["ssh.service"])
    @patch("module_admin.configuration", return_value=(False, ["custom.service"], False, False, False, False, False))
    def test_enable_without_docker(self, config, discover, group, write, access, run, policy, which):
        enable_all()
        self.assertEqual(write.call_args.args[1], ["custom.service", "ssh.service"])
        self.assertEqual(run.call_args.args[0], ["/usr/bin/systemctl", "enable", "--now", "ospulse-ssh-snapshot.timer"])
        self.assertEqual(run.call_count, 1)

    @patch("module_admin.shutil.which", return_value=None)
    @patch("module_admin.ensure_default_policy", return_value="public")
    @patch("module_admin.subprocess.run")
    @patch("module_admin.os.access", return_value=True)
    @patch("module_admin.write_config")
    @patch("module_admin.grp.getgrnam")
    @patch("module_admin.discover_services", return_value=["docker.service"])
    @patch("module_admin.configuration", return_value=(False, [], False, False, False, False, False))
    def test_enable_docker_timer_only(self, config, discover, group, write, access, run, policy, which):
        enable_all()
        self.assertEqual(run.call_args_list[0].args[0], ["/usr/bin/systemctl", "enable", "--now", "ospulse-docker-snapshot.timer"])
        self.assertEqual(run.call_args_list[2].args[0], ["/usr/bin/systemctl", "enable", "--now", "ospulse-ssh-snapshot.timer"])
        # os.access is patched True, so smartctl appears present and its timer is enabled.
        self.assertEqual(run.call_args_list[3].args[0], ["/usr/bin/systemctl", "enable", "--now", "ospulse-smart-snapshot.timer"])
        self.assertEqual(run.call_count, 4)
