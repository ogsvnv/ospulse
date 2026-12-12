import hashlib

from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from config.version import VERSION
from .models import AgentCommand, Host, LogEvent


class LogsTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser('logs-root', password='test-password')
        self.client = Client(enforce_csrf_checks=True)
        self.host = Host.objects.create(
            name='gamma-7', token_hash=hashlib.sha256(b'logs-token').hexdigest(),
            command_protocol=2, agent_version='26.12.01.1',
        )
        self.client.force_login(self.admin)
        self.csrf = self.client.get('/api/api-tokens/access/').json()['csrf_token']

    def test_update_command_events_are_recorded_once(self):
        response = self.client.post(
            f'/api/hosts/{self.host.pk}/commands/', {'type': 'UPDATE_AGENT'},
            content_type='application/json', HTTP_X_CSRFTOKEN=self.csrf,
        )
        self.assertEqual(response.status_code, 201)
        command = AgentCommand.objects.get(pk=response.json()['id'])
        command.status = 'delivered'
        command.save(update_fields=['status'])
        queued = LogEvent.objects.get(event_key=f'{command.pk}:queued')
        self.assertEqual(queued.status, 'info')
        result = Client().post(
            f'/api/agent/commands/{command.pk}/result/', {'status': 'updating'},
            content_type='application/json', HTTP_AUTHORIZATION='Bearer logs-token',
        )
        self.assertEqual(result.status_code, 200)
        event = LogEvent.objects.get(event_key=f'{command.pk}:updating')
        self.assertIn('gamma-7', event.message)
        self.assertIn('26.12.01.1', event.message)
        self.assertIn(VERSION, event.message)
        failed = Client().post(
            f'/api/agent/commands/{command.pk}/result/', {'status': 'failed', 'error': 'SSH timeout'},
            content_type='application/json', HTTP_AUTHORIZATION='Bearer logs-token',
        )
        self.assertEqual(failed.status_code, 200)
        error_event = LogEvent.objects.get(event_key=f'{command.pk}:error')
        self.assertIn('SSH timeout', error_event.message)

    def test_logs_api_filters_and_requires_authentication(self):
        LogEvent.objects.create(event_key='manual-1', host=self.host, status='error', message='SSH timeout')
        anonymous = Client().get('/api/logs/')
        self.assertIn(anonymous.status_code, (302, 403))
        response = self.client.get('/api/logs/?host=%s&status=error' % self.host.pk)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['total'], 1)
        self.assertEqual(response.json()['results'][0]['message'], 'SSH timeout')

        staff = get_user_model().objects.create_user('logs-staff', password='test-password', is_staff=True)
        staff_client = Client()
        staff_client.force_login(staff)
        self.assertEqual(staff_client.get('/api/logs/').status_code, 200)
