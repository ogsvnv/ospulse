import json
import os
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import module_admin
import website_client
from website_probe import Failure, run


class WebsitePolicyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "policy.json"

    def test_missing_policy_enabled_only_by_explicit_enable_all(self):
        self.assertEqual(website_client.read_policy(self.path), ("disabled", []))
        with patch("website_client.os.fchown"):
            self.assertEqual(website_client.ensure_default_policy(os.getgid(), self.path), "public")
        self.assertEqual(website_client.read_policy(self.path), ("public", None))
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o640)

    def test_existing_policy_preserved(self):
        for data, mode in [
            ({"hosts": ["example.com"]}, "allowlist"),
            ({"mode": "allowlist", "hosts": ["example.com"]}, "allowlist"),
            ({"mode": "disabled"}, "disabled"),
            ({"mode": "public"}, "public"),
            ({"mode": "public", "hosts": []}, "invalid"),
            ({"mode": "allowlist", "hosts": []}, "invalid"),
        ]:
            with self.subTest(data=data):
                self.path.write_text(json.dumps(data))
                original = self.path.read_bytes()
                self.assertEqual(website_client.ensure_default_policy(os.getgid(), self.path), mode)
                self.assertEqual(self.path.read_bytes(), original)
        self.path.write_text("{bad")
        self.assertEqual(website_client.ensure_default_policy(os.getgid(), self.path), "invalid")
        self.assertEqual(self.path.read_text(), "{bad")

    def test_parse_policy(self):
        self.assertEqual(website_client.parse_policy("public"), {"mode": "public"})
        self.assertEqual(website_client.parse_policy("-"), {"mode": "disabled"})
        self.assertEqual(website_client.parse_policy("EXAMPLE.COM example.com"),
                         {"mode": "allowlist", "hosts": ["example.com"]})
        for v in ("", "http://example.com", "*.example.com", "127.0.0.1", "public example.com"):
            with self.subTest(v=v), self.assertRaises(ValueError):
                website_client.parse_policy(v)

    def task(self, url="https://example.com", tool="http"):
        return {"id": str(uuid.uuid4()), "lease": str(uuid.uuid4()), "expires": time.time() + 30,
                "spec": {"url": url, "timeout": 2, "codes": [[200, 299]],
                         "redirects": 1, "text": "", "tool": tool}}

    @patch("website_client.execute")
    def test_public_targets_and_route_tools(self, execute):
        result = {"error": "", "http": 200, "ms": 10, "hops": []}
        execute.return_value = result
        for domain in ("example.com", "another.example"):
            task = self.task("https://" + domain)
            self.assertEqual(website_client.process(task, None)["result"], result)
            execute.assert_called_with(task["spec"], None)
        execute.reset_mock()
        for tool in ("ping", "traceroute"):
            self.assertEqual(website_client.process(self.task(tool=tool), None)["result"]["error"],
                             "policy_blocked")
        self.assertEqual(website_client.process(self.task(), [])["result"]["error"], "policy_blocked")
        execute.assert_not_called()
        for url in ("http://127.0.0.1", "http://169.254.169.254"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                website_client.process(self.task(url), None)
        self.assertEqual(website_client.process(self.task("http://example.com:8080"), None)["result"]["error"], "policy_blocked")
        execute.assert_not_called()

    @patch("website_probe.socket.getaddrinfo")
    def test_public_mode_blocks_private_dns_result(self, lookup):
        lookup.return_value = [(2, 1, 6, "", ("127.0.0.1", 443))]
        self.assertEqual(run(self.task()["spec"], None)["error"], "policy_blocked")

    @patch("module_admin.shutil.which", return_value=None)
    @patch("module_admin.ensure_default_policy", return_value="public")
    @patch("module_admin.subprocess.run")
    @patch("module_admin.os.access", return_value=False)
    @patch("module_admin.write_config")
    @patch("module_admin.discover_services", return_value=["ssh.service"])
    @patch("module_admin.configuration", return_value=(False, [], False, False, False, False, False))
    @patch("module_admin.grp.getgrnam")
    def test_enable_all_invokes_probe_policy(self, group, config, discover, write, access, run, ensure, which):
        group.return_value.gr_gid = 42
        module_admin.enable_all()
        ensure.assert_called_once_with(42)
        self.assertEqual(run.call_args.args[0], ["/usr/bin/systemctl", "enable", "--now", "ospulse-ssh-snapshot.timer"])


class ExactOriginTests(unittest.TestCase):
    @patch.dict(os.environ, {"OSPULSE_WEBSITE_ORIGINS":
                            "https://8.8.8.8:26449,https://[2606:4700:4700::1111]:8443"})
    def test_exact_origins_and_local_host_policy(self):
        from website_probe import target
        for uri in ("https://8.8.8.8:26449", "https://[2606:4700:4700::1111]:8443"):
            self.assertTrue(target(uri).port)
        for uri in ("http://8.8.8.8:26449", "https://8.8.8.8:26450", "https://127.0.0.1:26449"):
            with self.assertRaises(ValueError):
                target(uri)
        self.assertEqual(website_client.advertised_origins("allowlist",["8.8.8.8"]),["https://8.8.8.8:26449"])
