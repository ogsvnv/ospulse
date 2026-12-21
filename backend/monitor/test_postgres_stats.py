from django.contrib.auth import get_user_model
from django.test import TestCase
from .postgres_stats import collect


class PostgresStatsTests(TestCase):
    def test_unavailable_on_sqlite_without_query(self):
        data = collect()
        self.assertEqual((data['status'], data['reason']), ('unavailable', 'not_postgresql'))
        self.assertIsNone(data['size_bytes'])
        self.assertEqual(data['tables'], [])

    def test_endpoint_requires_admin_and_reports_status(self):
        response = self.client.get('/api/postgres-stats/')
        self.assertIn(response.status_code, (401, 403))
        user = get_user_model().objects.create_superuser('admin', password='testpassword')
        self.client.force_login(user)
        response = self.client.get('/api/postgres-stats/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['reason'], 'not_postgresql')