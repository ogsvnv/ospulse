import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from module_admin import select_services, write_config, enable_all

ROOT = Path(__file__).resolve().parents[1]


class UpgradeTests(unittest.TestCase):
    def test_updater_delegates_to_fetched_revision(self):
        # Exercise only the installer function, with a fake checkout, without
        # sudo, apt, network access, or systemd.
        source = (ROOT / "install-agent.sh").read_text()
        function = source[source.index("install_agent(){"):source.index("\nenable_all_modules(){")]
        fake_git = r'''
git(){
    local dest="${@: -1}"
    mkdir -p "$dest/agent"
    printf '%s\n' '#!/bin/bash' 'echo "NEW_INSTALLER:$1"' 'exit "${TEST_HELPER_RC:-0}"' > "$dest/agent/apply-update.sh"
}
installed(){ return 0; }
repo=unused
'''
        for mode, rc in (("update", 0), ("update-all", 0), ("update", 17)):
            with self.subTest(mode=mode, rc=rc):
                script = "set -euo pipefail\n" + fake_git + function + "\nexport TEST_HELPER_RC=" + str(rc) + "\ninstall_agent " + mode
                run = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=10)
                self.assertEqual(run.returncode, rc, run.stderr)
                self.assertIn("NEW_INSTALLER:" + mode, run.stdout)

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
            self.assertEqual(json.loads(path.read_text()), {"docker": True, "systemd": ["nginx.service"]})
            self.assertEqual(path.stat().st_mode & 0o777, 0o640)
            self.assertEqual(list(path.parent.iterdir()), [path])

    @patch("module_admin.ensure_default_policy", return_value="public")
    @patch("module_admin.subprocess.run")
    @patch("module_admin.os.access", return_value=False)
    @patch("module_admin.write_config")
    @patch("module_admin.grp.getgrnam")
    @patch("module_admin.discover_services", return_value=["ssh.service"])
    @patch("module_admin.configuration", return_value=(False, ["custom.service"]))
    def test_enable_without_docker(self, config, discover, group, write, access, run, policy):
        enable_all()
        self.assertEqual(write.call_args.args[1], ["custom.service", "ssh.service"])
        run.assert_not_called()

    @patch("module_admin.ensure_default_policy", return_value="public")
    @patch("module_admin.subprocess.run")
    @patch("module_admin.os.access", return_value=True)
    @patch("module_admin.write_config")
    @patch("module_admin.grp.getgrnam")
    @patch("module_admin.discover_services", return_value=["docker.service"])
    @patch("module_admin.configuration", return_value=(False, []))
    def test_enable_docker_timer_only(self, config, discover, group, write, access, run, policy):
        enable_all()
        self.assertEqual(run.call_args_list[0].args[0], ["/usr/bin/systemctl", "enable", "--now", "ospulse-docker-snapshot.timer"])
        self.assertEqual(run.call_count, 2)
