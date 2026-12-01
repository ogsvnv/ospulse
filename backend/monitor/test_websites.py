import io
import socket
import uuid
from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from monitor.tokens import create_host
from monitor.websites.models import Website
from monitor.websites.reports import site_data
from monitor.websites.service import claim, finish, tick
from website_probe import target, resolve, run, public_ip, execute

OK = {"error": "", "http": 200, "ms": 70, "hops": []}
DNS = {"error": "dns_failed", "http": None, "ms": 7, "hops": []}


class WebsiteTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = get_user_model().objects.create_user("ops", is_staff=True)
        self.client.force_login(self.user)
        self.host, self.token = create_host("source")
        self.host.last_seen = timezone.now()
        self.host.latest = {"website_probe": "enabled"}
        self.host.save()
        self.payload = {
            "name": "Example",
            "url": "https://example.com/private-path",
            "probes": [0, self.host.pk],
        }
        self.assertEqual(
            self.client.post("/api/sites/", self.payload, format="json").status_code, 201
        )
        self.site = Website.objects.get()
        self.now = timezone.now()

    def test_probe_policy_metadata_is_optional_and_validated(self):
        from monitor.extended import extended
        self.assertEqual(extended({"website_probe": "enabled"}),
                         {"website_probe": "enabled"})
        for mode in ("public", "allowlist", "disabled", "invalid"):
            self.assertEqual(extended({"website_probe_policy": mode}),
                             {"website_probe_policy": mode})
        with self.assertRaises(ValueError):
            extended({"website_probe_policy": "arbitrary"})
        self.host.latest["website_probe_policy"] = "public"
        self.host.save(update_fields=["latest"])
        data = self.client.get("/api/sites/inventory/").json()
        point = next(p for p in data["points"] if p["id"] == self.host.pk)
        self.assertEqual(point["policy"], "public")
        self.assertEqual(point["capability"], "enabled")

    def test_partial_uptime_gaps_and_expiry(self):
        tick(self.now)
        jobs = [claim(p, self.now) for p in self.site.probes]
        self.assertIsNone(claim(0, self.now))
        for p, j, r in zip(self.site.probes, jobs, [OK, DNS]):
            self.assertTrue(finish(p, j["id"], j["lease"], r, self.now))
        d = site_data(self.site, self.now + timedelta(days=1))
        self.assertEqual(d["status"], "unknown")
        self.assertEqual(d["windows"]["24h"]["uptime"], 100)
        self.assertLess(d["windows"]["24h"]["coverage"], 1)
        self.assertEqual(d["points"][1]["windows"]["24h"]["uptime"], 0)
        self.assertEqual(site_data(self.site, self.now)["status"], "partial")

    def test_offline_agent_and_stale_result(self):
        self.host.last_seen = self.now - timedelta(days=1)
        self.host.save()
        tick(self.now)
        self.assertIsNone(claim(self.host.pk, self.now))
        j = claim(0, self.now)
        self.assertFalse(finish(self.host.pk, j["id"], j["lease"], OK, self.now))
        self.assertFalse(finish(0, j["id"], uuid.uuid4(), OK, self.now))
        self.assertTrue(finish(0, j["id"], j["lease"], DNS, self.now))
        self.assertFalse(finish(0, j["id"], j["lease"], OK, self.now))
        d = site_data(self.site, self.now + timedelta(seconds=5))
        self.assertEqual(d["status"], "incomplete_down")
        self.assertIsNone(d["windows"]["24h"]["uptime"])
        self.assertEqual(d["points"][1]["last"]["error"], "probe_offline")

    def test_change_and_archive_keep_log(self):
        tick(self.now)
        job = claim(0, self.now)
        path = f"/api/sites/{self.site.pk}/"
        self.assertEqual(
            self.client.put(
                path, {**self.payload, "revision": 1, "probes": [0]}, format="json"
            ).status_code,
            200,
        )
        self.assertFalse(finish(0, job["id"], job["lease"], OK, self.now))
        self.assertEqual(
            self.client.delete(path, {"revision": 2, "name": "wrong"}, format="json").status_code,
            400,
        )
        self.assertEqual(
            self.client.delete(path, {"revision": 2, "name": "Example"}, format="json").status_code,
            200,
        )
        self.assertEqual(self.client.get("/api/sites/").json()["total"], 0)
        self.assertEqual(self.client.get("/api/sites/log/").json()["total"], 2)
        self.assertNotContains(self.client.get("/api/sites/log/?format_csv=1"), "private-path")

    def test_agent_token_scoped_and_manual_isolation(self):
        r = self.client.post(
            f"/api/sites/{self.site.pk}/run/", {"probes": [self.host.pk]}, format="json"
        )
        self.assertEqual(r.status_code, 202)
        agent = APIClient()
        path = "/api/sites/agent/"
        auth = {"HTTP_AUTHORIZATION": "Bearer " + self.token, "secure": True}
        task = agent.post(path + "claim/", {}, format="json", **auth).json()
        msg = {"id": task["id"], "lease": task["lease"], "result": OK}
        self.assertEqual(agent.post(path + "result/", msg, format="json").status_code, 401)
        self.assertEqual(agent.post(path + "result/", msg, format="json", **auth).status_code, 200)
        self.assertEqual(agent.post(path + "result/", msg, format="json", **auth).status_code, 409)
        self.assertFalse(self.site.spans.exists())
        self.assertEqual(
            self.client.get("/api/sites/log/?cycle=" + r.json()["cycle"]).json()["total"], 1
        )

    def test_staff_and_csrf(self):
        untrusted = APIClient(enforce_csrf_checks=True)
        self.assertIn(untrusted.get("/api/sites/log/").status_code, (401, 403))
        untrusted.force_login(self.user)
        self.assertEqual(
            untrusted.post("/api/sites/", self.payload, format="json").status_code, 403
        )
        self.assertEqual(
            self.client.post(
                "/api/sites/", {**self.payload, "url": "http://127.0.0.1"}, format="json"
            ).status_code,
            400,
        )


class ProbeTests(TestCase):
    def setUp(self):
        self.spec = dict(
            url="http://example.com/private",
            timeout=2,
            codes=[[200, 299]],
            redirects=2,
            text="",
            tool="http",
        )

    def test_network_policy(self):
        for addr in (
            "127.1.1.1",
            "169.254.169.254",
            "::1",
            "::ffff:8.8.8.8",
            "64:ff9b::808:808",
            "224.1.1.1",
            "168.63.129.16",
        ):
            with self.subTest(addr=addr), self.assertRaises(ValueError):
                public_ip(addr)
        with patch(
            "socket.getaddrinfo",
            return_value=[(0, 0, 0, "", ("8.8.8.8", 80)), (0, 0, 0, "", ("127.0.0.1", 80))],
        ):
            with self.assertRaises(ValueError):
                resolve("example.com", 80)
        for url in (
            "file:///etc/hosts",
            "http://example.com:25/",
            "http://user@example.com",
            "http://example.com/?token=x",
        ):
            with self.assertRaises(ValueError):
                target(url)

    def fake_http(self, reply, spec=None):
        with (
            patch("website_probe.resolve", return_value=["8.8.8.8"]),
            patch("socket.socket") as factory,
        ):
            sock = factory.return_value.__enter__.return_value
            sock.getpeername.return_value = ("8.8.8.8", 80)
            sock.makefile.return_value = io.BufferedReader(io.BytesIO(reply))
            result = run(spec or self.spec, ["example.com"])
            sock.connect.assert_called_once_with(("8.8.8.8", 80))
            return result

    def test_http_and_redirects(self):
        self.assertEqual(self.fake_http(b"HTTP/1.1 200 OK\r\n\r\nhello")["error"], "")
        self.assertEqual(self.fake_http(b"HTTP/1.1 404 Error\r\n\r\n")["error"], "http_unexpected")
        self.assertEqual(
            self.fake_http(b"HTTP/1.1 200 OK\r\n\r\nabc", {**self.spec, "text": "xyz"})["error"],
            "content_mismatch",
        )
        r = self.fake_http(b"HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1/\r\n\r\n")
        self.assertEqual(r["error"], "policy_blocked")
        self.assertNotIn("private", str(r))

    def test_local_policy_and_dns(self):
        self.assertEqual(execute(self.spec, [])["error"], "policy_blocked")
        with patch("socket.getaddrinfo", side_effect=socket.gaierror):
            self.assertEqual(run(self.spec, None)["error"], "dns_failed")

    def test_tls_errors_and_deadline_keep_safe_phases(self):
        import ssl

        spec = {**self.spec, "url": "https://example.com/"}
        for code, expected in [(10, "tls_expired"), (62, "tls_invalid")]:
            err = ssl.SSLCertVerificationError()
            err.verify_code = code
            with (
                patch("website_probe.resolve", return_value=["8.8.8.8"]),
                patch("socket.socket") as factory,
                patch("ssl.create_default_context") as ctx,
            ):
                sock = factory.return_value.__enter__.return_value
                sock.getpeername.return_value = ("8.8.8.8", 443)
                ctx.return_value.wrap_socket.side_effect = err
                result = run(spec, ["example.com"])
                self.assertEqual(result["error"], expected)
                self.assertIn("tcp", result["hops"][0]["phases"])
                self.assertIsNone(result["http"])

    def test_header_values_are_allowlisted(self):
        r = self.fake_http(
            b"HTTP/1.1 200 OK\r\nSet-Cookie: token=private\r\nContent-Type: text/html;token=private\r\n\r\n",
            {**self.spec, "tool": "headers"},
        )
        self.assertEqual(r["hops"][0]["headers"], {"Content-Type": "text/html"})
        self.assertNotIn("private", str(r))
