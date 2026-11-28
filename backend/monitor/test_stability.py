import hashlib
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from config.version import VERSION
from .models import Host, Sample


class StabilityTests(TestCase):
    def setUp(self):
        self.host = Host.objects.create(name='test', token_hash=hashlib.sha256(b'test').hexdigest())
        self.metrics = dict(cpu=1, ram=2, swap=0, disk=3, rx=0, tx=0, uptime=100, load=0.1)
        self.client.force_login(get_user_model().objects.create_user('staff', is_staff=True))

    def ingest(self, metrics):
        return self.client.post('/api/ingest/', metrics, content_type='application/json',
                                HTTP_AUTHORIZATION='Bearer test')

    def test_offline_online_and_history(self):
        self.assertFalse(self.client.get('/api/hosts/').json()[0]['online'])
        self.assertEqual(self.ingest(self.metrics).status_code, 200)
        self.assertTrue(self.client.get('/api/hosts/').json()[0]['online'])
        Host.objects.filter(pk=self.host.pk).update(last_seen=timezone.now()-timedelta(seconds=31))
        self.assertFalse(self.client.get('/api/hosts/').json()[0]['online'])
        self.assertEqual(self.ingest(self.metrics).status_code, 200)
        detail = self.client.get(f'/api/hosts/{self.host.pk}/').json()
        self.assertTrue(detail['online'])
        self.assertEqual(len(detail['history']), 2)

    def test_huge_integer_is_bad_request(self):
        self.assertEqual(self.ingest({**self.metrics,'rx':10**400}).status_code,400)
        self.assertEqual(Sample.objects.count(),0)

    def test_version(self):
        self.assertEqual(self.client.get('/api/auth/session/').json()['version'],VERSION)
