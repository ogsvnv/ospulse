import hashlib
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from .models import Host, Sample


class AgentVersionTests(TestCase):
    def setUp(self):
        self.host = Host.objects.create(name='wob', token_hash=hashlib.sha256(b'wob').hexdigest())
        self.other = Host.objects.create(name='park', token_hash=hashlib.sha256(b'park').hexdigest())
        self.client.force_login(get_user_model().objects.create_user('staff', is_staff=True))
        self.metrics = dict(cpu=1, ram=2, swap=0, disk=3, rx=4, tx=5, uptime=100, load=0.1)

    def ingest(self, token='wob', **extra):
        return self.client.post('/api/ingest/', {**self.metrics, **extra},
                                content_type='application/json', HTTP_AUTHORIZATION='Bearer ' + token)

    def detail(self):
        return self.client.get(f'/api/hosts/{self.host.pk}/').json()

    def test_version_lifecycle(self):
        self.assertIsNone(self.detail()['agent_version'])
        response = self.client.post(
            '/api/ingest/', self.metrics, content_type='application/json',
            HTTP_AUTHORIZATION='Bearer wob', HTTP_X_REAL_IP='203.0.113.7',
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self.detail()['agent_version'])
        self.assertEqual(self.detail()['ip_address'], '203.0.113.7')
        self.assertEqual(self.ingest(agent_version='0.1.1').status_code, 200)
        self.host.refresh_from_db()
        self.assertEqual(self.host.agent_version, '0.1.1')
        self.assertEqual(self.ingest(token='park', agent_version='0.2.0-rc.1+build.2').status_code, 200)
        versions = {row['name']:row['agent_version'] for row in self.client.get('/api/hosts/').json()}
        self.assertEqual(versions, {'wob':'0.1.1','park':'0.2.0-rc.1+build.2'})
        self.assertEqual(self.ingest(agent_version='26.12.10.1').status_code, 200)
        self.assertEqual(self.ingest(agent_version='0.2.0').status_code, 200)
        self.assertEqual(self.ingest().status_code, 200)
        Host.objects.filter(pk=self.host.pk).update(last_seen=timezone.now()-timedelta(seconds=31))
        detail = self.detail()
        self.assertFalse(detail['online'])
        self.assertEqual(detail['agent_version'], '0.2.0')
        # Every successful ingest creates a metrics sample, even without a version.
        self.assertEqual(len(detail['history']), 5)

    def test_invalid_versions_are_rejected_without_writing(self):
        self.assertEqual(self.ingest(agent_version='0.1.1').status_code, 200)
        self.host.refresh_from_db()
        previous = self.host.last_seen
        for value in (None, '', 1, [], {}, 'v1.2.3', '01.2.3', '1.2', '1.2.3-01',
                      '1.2.3+', '1.2.3 ', '1.2.3\n', '1.2.3+'+'x'*65,
                      '26.13.10.1', '26.02.30.1', '26.12.10.0', '26.12.10.01'):
            with self.subTest(value=value):
                response = self.ingest(agent_version=value)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()['error'], 'agent_version')
        self.host.refresh_from_db()
        self.assertEqual(self.host.agent_version, '0.1.1')
        self.assertEqual(self.host.last_seen, previous)
        self.assertEqual(Sample.objects.filter(host=self.host).count(), 1)

    def test_invalid_token_cannot_change_version(self):
        self.assertEqual(self.ingest(token='wrong', agent_version='1.0.0').status_code, 401)
        self.assertIsNone(self.detail()['agent_version'])

    def test_invalid_reported_ip_is_not_exposed(self):
        response = self.client.post(
            '/api/ingest/', self.metrics, content_type='application/json',
            HTTP_AUTHORIZATION='Bearer wob', HTTP_X_REAL_IP='not-an-ip',
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self.detail()['ip_address'])
