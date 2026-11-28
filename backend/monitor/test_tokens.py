import hashlib
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, Client
from .models import Host, Sample


class TokenTests(TestCase):
    url = '/api/api-tokens/'
    metrics = dict(cpu=1, ram=2, swap=0, disk=3, rx=0, tx=0, uptime=100, load=0.1)

    def setUp(self):
        self.admin = get_user_model().objects.create_superuser('root', password='test-password')
        self.client = Client(enforce_csrf_checks=True)

    def login(self):
        self.client.force_login(self.admin)
        r = self.client.get(self.url + 'access/')
        self.assertEqual(r.status_code, 200)
        return r.json()['csrf_token']

    def post(self, url, data, csrf):
        return self.client.post(url, data, content_type='application/json', HTTP_X_CSRFTOKEN=csrf)

    def ingest(self, token):
        return self.client.post('/api/ingest/', self.metrics, content_type='application/json',
                                HTTP_AUTHORIZATION='Bearer ' + token)

    def test_permissions(self):
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.force_login(get_user_model().objects.create_user('staff', is_staff=True))
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.get(self.url + 'access/').status_code, 403)
        self.assertEqual(self.post(self.url, {'name': 'bad'}, '').status_code, 403)

    def test_create_rotate_revoke(self):
        csrf = self.login()
        self.assertEqual(self.post(self.url, {'name': 'park'}, '').status_code, 403)
        r = self.post(self.url, {'name': 'park'}, csrf)
        self.assertEqual(r.status_code, 201)
        self.assertIn('no-store', r['Cache-Control'])
        payload = r.json()
        token, pk = payload['token'], payload['id']
        host = Host.objects.get(pk=pk)
        self.assertEqual(host.token_hash, hashlib.sha256(token.encode()).hexdigest())
        self.assertIsNotNone(payload['created_at'])
        self.assertEqual(self.ingest(token).status_code, 200)
        listing = self.client.get(self.url)
        self.assertNotContains(listing, token)
        self.assertNotContains(listing, host.token_hash)
        self.assertEqual(self.post(self.url, {'name': 'park'}, csrf).status_code, 409)
        self.assertEqual(self.post(self.url, {'name': '  '}, csrf).status_code, 400)
        rotate = self.url + f'{pk}/rotate/'
        self.assertEqual(self.post(rotate, {}, '').status_code, 403)
        new = self.post(rotate, {}, csrf).json()['token']
        self.assertNotEqual(token, new)
        self.assertEqual(self.ingest(token).status_code, 401)
        self.assertEqual(self.ingest(new).status_code, 200)
        revoke = self.url + f'{pk}/revoke/'
        self.assertEqual(self.post(revoke, {}, csrf).status_code, 200)
        self.assertEqual(self.ingest(new).status_code, 401)
        self.assertEqual(Sample.objects.filter(host=host).count(), 2)
        host.refresh_from_db()
        self.assertFalse(host.token_active)
        self.assertTrue(self.post(rotate, {}, csrf).json()['active'])
        self.assertEqual(self.post(self.url + '999999/revoke/', {}, csrf).status_code, 404)

    def test_legacy_and_cli(self):
        self.login()
        Host.objects.create(name='old', token_hash=hashlib.sha256(b'legacy').hexdigest())
        self.assertEqual(self.ingest('legacy').status_code, 200)
        output = StringIO()
        call_command('add_host', 'cli', stdout=output)
        self.assertEqual(self.ingest(output.getvalue().strip()).status_code, 200)
        self.assertIsNotNone(Host.objects.get(name='cli').token_created_at)
