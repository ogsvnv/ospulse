from datetime import timedelta
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from monitor.models import Problem, Notification, AlertSettings
from monitor.tokens import create_host
from monitor.websites.models import Website, WebsiteSpan, WebsiteAudit, MaintenanceWindow
from monitor.websites.service import DEFAULTS, schedule, claim, finish, expire
from monitor.websites.operations import config, cleanup, occurrences
from monitor.websites.reports import site_windows
from monitor.websites.incidents import reconcile
from monitor.telegram_delivery import claim as claim_notice

OK = {"error": "", "http": 200, "ms": 40, "hops": []}
FAIL = {"error": "http_unexpected", "http": 500, "ms": 20, "hops": []}


class OperationsTests(TestCase):
    def setUp(self):
        self.now = timezone.now()
        self.user = get_user_model().objects.create_superuser("operator")
        self.client = APIClient()
        self.client.force_login(self.user)
        self.site = Website.objects.create(
            name="private site",
            url="https://example.com/hidden",
            probes=[0],
            options={**DEFAULTS, "failures": 1},
            created=self.now - timedelta(days=35),
        )
        self.cfg = AlertSettings.objects.create(
            pk=1,
            enabled=True,
            token_encrypted="placeholder",
            recipients=[{"chat_id": "100", "enabled": True}],
            public_url="https://monitor.example",
        )

    def check(self, result, now, site=None):
        site = site or self.site
        cycle = schedule(site, now)
        job = claim(0, now)
        self.assertTrue(finish(0, job["id"], job["lease"], result, now))
        return cycle

    def test_outbox_incident_recovery_and_gap(self):
        cycle = self.check(FAIL, self.now)
        p = Problem.objects.get(site=self.site, rule="website_outage")
        group = p.parent
        self.assertIsNotNone(group)
        self.assertEqual(Notification.objects.filter(problem=group, kind="opened").count(), 1)
        self.assertIn(str(cycle.pk), Notification.objects.get(problem=group, kind="opened").link)
        self.assertFalse(Notification.objects.filter(text__contains="/hidden").exists())
        self.check(
            {**FAIL, "error": "probe_timeout", "http": None}, self.now + timedelta(seconds=60)
        )
        p.refresh_from_db()
        self.assertEqual(p.state, "active")
        sent = Notification.objects.get(problem=group, kind="opened")
        sent.state = "sent"
        sent.save()
        self.check(OK, self.now + timedelta(seconds=120))
        group.refresh_from_db()
        self.assertEqual(group.state, "resolved")
        self.assertEqual(Notification.objects.filter(problem=group, kind="resolved").count(), 1)
        reconcile(self.now + timedelta(seconds=121))
        self.assertEqual(Notification.objects.filter(problem=group, kind="resolved").count(), 1)

    def test_windows_preserve_uptime_and_recheck_afterwards(self):
        w = MaintenanceWindow.objects.create(
            site=self.site,
            start=self.now,
            created=self.now,
            minutes=1,
            repeat="daily",
            zone="Europe/Samara",
            exclude_sla=True,
            reason="test",
        )
        self.check(FAIL, self.now)
        self.assertIsNone(claim_notice(self.now))
        r = site_windows(self.site, -1, None, self.now + timedelta(seconds=30))["24h"]
        self.assertEqual(r["downtime"], 30)
        self.assertEqual(r["sla_downtime"], 0)
        self.assertEqual(r["excluded"], 30)
        reconcile(self.now + timedelta(seconds=61))
        self.assertTrue(
            Notification.objects.filter(problem__rule="website_group", kind="opened").exists()
        )
        self.assertEqual(len(list(occurrences(w, self.now, self.now + timedelta(hours=25)))), 2)

    def test_expired_jobs_and_cleanup_leave_spans(self):
        self.check(OK, self.now)
        cycle = schedule(self.site, self.now + timedelta(seconds=60))
        self.assertIsNotNone(claim(0, self.now + timedelta(seconds=61)))
        expire(self.site, self.now + timedelta(seconds=90))
        self.assertEqual(cycle.jobs.get().result["error"], "probe_timeout")
        cfg = config()
        cfg.retention = 1
        cfg.save()
        cleanup(self.now + timedelta(days=2))
        self.assertFalse(self.site.checkcycle_set.exists())
        self.assertTrue(self.site.spans.filter(status="up").exists())
        self.assertEqual(
            site_windows(self.site, -1, None, self.now + timedelta(days=2))["30d"]["uptime"], 100
        )

    def test_public_projection_and_disable(self):
        anon = APIClient()
        self.assertEqual(anon.get("/api/sites/public/").status_code, 404)
        settings = self.client.get("/api/sites/settings/").json()
        update = {
            **settings,
            "publication": True,
            "public_sites": [{"site": self.site.pk, "label": "Портал", "group": "Общие"}],
        }
        self.assertEqual(
            self.client.put("/api/sites/settings/", update, format="json").status_code, 200
        )
        self.check(OK, self.now)
        data = anon.get("/api/sites/public/").json()
        self.assertEqual(set(data["sites"][0]), {"name", "group", "status", "history"})
        self.assertNotIn("private", str(data))
        self.assertNotIn("example.com", str(data))
        self.assertIn(anon.get("/api/sites/log/").status_code, (401, 403))
        self.site.archived = True
        self.site.save()
        self.assertEqual(anon.get("/api/sites/public/").json()["sites"], [])

    def test_dependency_disappearance_does_not_replace_container(self):
        host, _ = create_host("host")
        host.last_seen = self.now
        host.latest = {
            "modules": {
                "docker": {
                    "status": "ok",
                    "collected_at": int(self.now.timestamp()),
                    "rows": [{"id": "a" * 64, "name": "web", "state": "exited"}],
                }
            }
        }
        host.save()
        root = f"/api/sites/{self.site.pk}/dependencies/"
        dep = {
            "host": host.pk,
            "kind": "docker",
            "key": "a" * 64,
            "role": "frontend",
            "critical": True,
        }
        self.assertEqual(
            self.client.put(root, [dep], format="json").json()["items"][0]["state"], "down"
        )
        host.latest["modules"]["docker"]["rows"][0]["id"] = "b" * 64
        host.save()
        self.assertEqual(self.client.get(root).json()["items"][0]["state"], "unknown")

    def test_settings_conflict_and_filters(self):
        cfg = self.client.get("/api/sites/settings/").json()
        self.assertEqual(
            self.client.put(
                "/api/sites/settings/", dict(cfg, retention=7), format="json"
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.put("/api/sites/settings/", cfg, format="json").status_code, 409
        )
        self.assertEqual(self.client.get("/api/sites/?status=waiting").json()["total"], 1)
        self.check(FAIL, self.now)
        self.assertEqual(self.client.get("/api/sites/?status=down").json()["total"], 1)
        self.assertEqual(self.client.get("/api/sites/?status=up").json()["total"], 0)

    def test_detail_and_history_gaps_with_null_http(self):
        self.check({**FAIL, "http": None, "ms": None, "error": "dns_failed"}, self.now)
        data = self.client.get(f"/api/sites/{self.site.pk}/?period=10m").json()
        self.assertEqual(len(data["history"]), 60)
        self.assertEqual(sum(b["count"] for b in data["history"]), 1)
        self.assertEqual(data["points"][0]["last"]["http"], None)
        self.assertEqual(data["windows"]["24h"]["uptime"], 0)

    def test_correlated_probe_and_independent_sites(self):
        host, _ = create_host("probe")
        host.last_seen = self.now
        host.latest = {"website_probe": "enabled"}
        host.save()
        self.site.probes = [0, host.pk]
        self.site.save()
        other = Website.objects.create(
            name="Second",
            url="https://other.example",
            probes=[0, host.pk],
            options=self.site.options,
        )
        for site in [self.site, other]:
            schedule(site, self.now)
            for p, r in [(0, OK), (host.pk, FAIL)]:
                j = claim(p, self.now)
                self.assertTrue(finish(p, j["id"], j["lease"], r, self.now))
        group = Problem.objects.get(rule="website_group", state="active")
        self.assertEqual(group.evidence["kind"], "point")
        self.assertEqual(set(group.evidence["sites"]), {"private site", "Second"})
        self.assertEqual(group.children.count(), 2)
        self.assertFalse(Problem.objects.filter(rule="website_outage").exists())

    def test_changed_goal_and_window_overlap(self):
        a = self.now - timedelta(days=1)
        self.site.created = a - timedelta(days=5)
        self.site.save()
        WebsiteSpan.objects.create(site=self.site, probe=-1, status="down", start=a, end=self.now)
        first = WebsiteAudit.objects.create(
            site=self.site, actor="ops", action="create", detail={"sla": 90}
        )
        second = WebsiteAudit.objects.create(
            site=self.site, actor="ops", action="update", detail={"sla": 100}
        )
        WebsiteAudit.objects.filter(pk=first.pk).update(at=a)
        WebsiteAudit.objects.filter(pk=second.pk).update(at=a + timedelta(hours=12))
        for minutes in (30, 60):
            MaintenanceWindow.objects.create(
                site=self.site,
                start=a,
                created=a,
                minutes=minutes,
                zone="Europe/Samara",
                exclude_sla=True,
                reason="test",
            )
        r = site_windows(self.site, -1, None, self.now)["24h"]
        self.assertAlmostEqual(r["budget"], 11 * 3600 * 0.1)
        self.assertEqual(r["downtime"], 86400)
        self.assertEqual(r["sla_downtime"], 23 * 3600)
