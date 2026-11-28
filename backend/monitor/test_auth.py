from datetime import timedelta
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from .models import LoginAttempt


@override_settings(ALLOWED_HOSTS=['testserver', 'ospulse.example.com'],
                   CSRF_TRUSTED_ORIGINS=['https://ospulse.example.com'])
class AuthTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_superuser('admin', password='test-password')
        self.staff = User.objects.create_user('staff', password='test-password', is_staff=True)
        self.normal = User.objects.create_user('normal', password='test-password')
        self.client = Client(enforce_csrf_checks=True)

    def session(self):
        return self.client.get('/api/auth/session/')

    def post(self, action, data, csrf=None, **extra):
        return self.client.post('/api/auth/' + action + '/', data, content_type='application/json',
                                HTTP_X_CSRFTOKEN=csrf or '', **extra)

    def login(self, username='admin', password='test-password'):
        return self.post('login', {'username': username, 'password': password}, self.session().json()['csrf_token'])

    def test_login_logout_and_session(self):
        self.assertFalse(self.session().json()['authenticated'])
        self.assertEqual(self.client.get('/api/hosts/').status_code, 403)
        self.assertEqual(self.post('login', {'username':'admin','password':'test-password'}).status_code, 403)
        result = self.login()
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.json()['can_manage_tokens'])
        self.assertIn('no-store', result['Cache-Control'])
        self.assertTrue(self.session().json()['authenticated'])
        self.assertEqual(self.client.get('/api/hosts/').status_code, 200)
        self.assertEqual(self.post('logout', {}).status_code, 403)
        self.assertEqual(self.post('logout', {}, result.json()['csrf_token']).status_code, 200)
        self.assertFalse(self.session().json()['authenticated'])
        self.assertEqual(self.client.get('/api/hosts/').status_code, 403)

    def test_permissions_and_generic_error(self):
        bad = self.login('unknown').json()
        self.assertEqual(self.login('normal').json(), bad)
        self.user.is_active = False
        self.user.save()
        self.assertEqual(self.login('admin').json(), bad)
        result = self.login('staff')
        self.assertEqual(result.status_code, 200)
        self.assertFalse(result.json()['can_manage_tokens'])
        self.assertEqual(self.client.get('/api/api-tokens/').status_code, 403)

    def test_rate_limit_and_expiry(self):
        for _ in range(5):
            self.assertEqual(self.login('admin', 'wrong').status_code, 401)
        result = self.login('ADMIN')
        self.assertEqual(result.status_code, 429)
        self.assertEqual(result['Retry-After'], '300')
        LoginAttempt.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.login().status_code, 200)

    def test_ip_limit(self):
        for i in range(30):
            self.assertEqual(self.login('missing'+str(i), 'wrong').status_code, 401)
        self.assertEqual(self.login().status_code, 429)

    @override_settings(SESSION_COOKIE_SECURE=True, CSRF_COOKIE_SECURE=True)
    def test_https_reverse_proxy_and_csrf(self):
        headers = dict(HTTP_HOST='ospulse.example.com', HTTP_X_FORWARDED_PROTO='https')
        session = self.client.get('/api/auth/session/', **headers)
        csrf = session.json()['csrf_token']
        self.assertTrue(session.cookies['csrftoken']['secure'])
        self.assertEqual(self.post('login', {'username':'admin','password':'test-password'}, csrf,
                                   HTTP_ORIGIN='https://evil.example', **headers).status_code, 403)
        result = self.post('login', {'username':'admin','password':'test-password'}, csrf,
                           HTTP_ORIGIN='https://ospulse.example.com', **headers)
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.cookies['sessionid']['secure'])
        self.assertTrue(result.cookies['sessionid']['httponly'])
