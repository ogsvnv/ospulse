import hashlib

from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from .models import AgentCommand, Host


class AgentCommandTests(TestCase):
    metrics = dict(cpu=1, ram=2, swap=0, disk=3, rx=0, tx=0, uptime=100, load=0.1, command_protocol=1)

    def setUp(self):
        self.admin = get_user_model().objects.create_superuser('root', password='test-password')
        self.client = Client(enforce_csrf_checks=True)
        self.host = Host.objects.create(
            name='gamma-7', token_hash=hashlib.sha256(b'agent-token').hexdigest(), command_protocol=1,
        )

    def admin_csrf(self):
        self.client.force_login(self.admin)
        return self.client.get('/api/api-tokens/access/').json()['csrf_token']

    def test_command_is_delivered_and_result_is_bound_to_host(self):
        csrf = self.admin_csrf()
        response = self.client.post(
            f'/api/hosts/{self.host.pk}/commands/', {'type': 'COLLECT_DIAGNOSTICS'},
            content_type='application/json', HTTP_X_CSRFTOKEN=csrf,
        )
        self.assertEqual(response.status_code, 201)
        command_id = response.json()['id']
        self.assertEqual(response.json()['status'], 'queued')

        ingest = Client().post(
            '/api/ingest/', self.metrics, content_type='application/json',
            HTTP_AUTHORIZATION='Bearer agent-token',
        )
        self.assertEqual(ingest.status_code, 200)
        self.assertEqual(ingest.json()['commands'][0]['id'], command_id)
        command = AgentCommand.objects.get(pk=command_id)
        self.assertEqual(command.status, 'delivered')

        result = Client().post(
            f'/api/agent/commands/{command_id}/result/',
            {'status': 'succeeded', 'result': {'agent_version': '26.12.11.2'}},
            content_type='application/json', HTTP_AUTHORIZATION='Bearer agent-token',
        )
        self.assertEqual(result.status_code, 200)
        command.refresh_from_db()
        self.assertEqual(command.status, 'succeeded')
        self.assertEqual(command.result['agent_version'], '26.12.11.2')

    def test_unknown_command_and_duplicate_pending_command_are_rejected(self):
        csrf = self.admin_csrf()
        url = f'/api/hosts/{self.host.pk}/commands/'
        bad = self.client.post(url, {'type': 'RUN_SHELL'}, content_type='application/json', HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(bad.status_code, 400)
        AgentCommand.objects.create(host=self.host, command_type='REFRESH_INVENTORY')
        duplicate = self.client.post(url, {'type': 'COLLECT_DIAGNOSTICS'}, content_type='application/json', HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(duplicate.status_code, 409)

    def test_legacy_agent_does_not_receive_commands(self):
        Host.objects.filter(pk=self.host.pk).update(command_protocol=0)
        command = AgentCommand.objects.create(host=self.host, command_type='REFRESH_INVENTORY')
        response = Client().post(
            '/api/ingest/', {key: value for key, value in self.metrics.items() if key != 'command_protocol'},
            content_type='application/json', HTTP_AUTHORIZATION='Bearer agent-token',
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['commands'], [])
        command.refresh_from_db()
        self.assertEqual(command.status, 'queued')
        self.assertEqual(self.host.__class__.objects.get(pk=self.host.pk).command_protocol, 0)

    def test_inactive_token_cannot_receive_or_report_commands(self):
        self.host.command_protocol = 1
        self.host.save(update_fields=['command_protocol'])
        command = AgentCommand.objects.create(host=self.host, command_type='REFRESH_INVENTORY')
        self.host.token_active = False
        self.host.save(update_fields=['token_active'])
        response = Client().post(
            '/api/ingest/', self.metrics, content_type='application/json',
            HTTP_AUTHORIZATION='Bearer agent-token',
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(command.status, 'queued')
