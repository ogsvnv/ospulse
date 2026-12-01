from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient
from django.utils import timezone
from monitor.websites.models import Website, WebsiteSpan
from monitor.websites.service import DEFAULTS


class DashboardTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = get_user_model().objects.create_user("operator", is_staff=True)
        self.client.force_login(self.user)

    def test_paged_dashboard_safe_origins(self):
        Website.objects.bulk_create(
            [
                Website(
                    name=f"Site {i}",
                    url="https://example.com/check",
                    probes=[0],
                    options=DEFAULTS,
                    enabled=i % 2 == 0,
                    archived=i == 51,
                )
                for i in range(52)
            ]
        )
        rows = []
        cursor = 0
        while cursor is not None:
            data = self.client.get("/api/sites/dashboard/", {"after": cursor}).json()
            self.assertLessEqual(len(data["items"]), 25)
            rows.extend(data["items"])
            cursor = data["next"]
        self.assertEqual(len({s["id"] for s in rows}), 51)
        self.assertEqual({s["status"] for s in rows}, {"waiting", "disabled"})
        self.assertTrue(
            all(
                s["address"] == "example.com" and s["windows"]["24h"]["uptime"] is None
                for s in rows
            )
        )
        pk = rows[0]["id"]
        self.assertNotContains(self.client.get(f"/api/sites/{pk}/"), "/check")
        self.assertEqual(
            self.client.get(f"/api/sites/{pk}/?edit=1").json()["url"],
            "https://example.com/check",
        )

    def test_personal_preferences(self):
        url = "/api/sites/preferences/"
        self.assertEqual(self.client.get(url).json()["view"], "cards")
        self.assertEqual(self.client.get(url).json()["theme"], "dark")
        self.assertEqual(
            self.client.patch(url, {"view": "noc"}, format="json").status_code, 200
        )
        self.assertEqual(
            self.client.patch(url, {"view": "other"}, format="json").status_code, 400
        )
        for theme in ("light", "system"):
            self.assertEqual(self.client.patch(url, {"theme": theme}, format="json").json()["theme"], theme)
        for invalid_theme in ("blue", True, None, {}):
            self.assertEqual(self.client.patch(url, {"theme": invalid_theme}, format="json").status_code, 400)
        self.client.force_login(
            get_user_model().objects.create_user("other", is_staff=True)
        )
        self.assertEqual(self.client.get(url).json()["view"], "cards")
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(url).json()["view"], "noc")
        self.assertEqual(self.client.get(url).json()["theme"], "system")
        self.assertEqual(self.client.get("/api/sites/settings/").status_code, 403)

    @patch.dict("os.environ", {"OSPULSE_WEBSITE_ORIGINS": "https://example.com:8443"})
    def test_exact_origin(self):
        def create(url):
            return self.client.post(
                "/api/sites/",
                {"name": "Monitor", "url": url, "probes": [0]},
                format="json",
            )

        self.assertEqual(create("https://example.com:8443/check").status_code, 201)
        self.assertEqual(create("http://example.com:8443/check").status_code, 400)
        self.assertEqual(create("https://example.com:8444/check").status_code, 400)

    def test_dashboard_uses_current_span_before_future_projection(self):
        site = Website.objects.create(
            name="Example", url="https://example.com", probes=[0], options=DEFAULTS
        )
        now = timezone.now()
        expiry = now + timedelta(seconds=30)
        current_start = now - timedelta(seconds=15)
        WebsiteSpan.objects.bulk_create([
            WebsiteSpan(site=site, probe=-1, status="up", start=current_start, end=expiry),
            WebsiteSpan(site=site, probe=-1, status="down", start=expiry,
                        end=expiry + timedelta(seconds=30)),
        ])
        row = self.client.get("/api/sites/dashboard/").json()["items"][0]
        self.assertEqual(row["status"], "up")
        self.assertEqual(row["since"], current_start.isoformat().replace("+00:00", "Z"))
