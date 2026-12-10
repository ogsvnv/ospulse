import hashlib

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.utils import timezone
from datetime import timedelta

from config.version import VERSION
from .models import AgentCommand, AgentUpdateBatch, Host


class AgentCommandTests(TestCase):
    metrics = dict(cpu=1, ram=2, swap=0, disk=3, rx=0, tx=0, uptime=100, load=0.1, command_protocol=2)

    def setUp(self):
        self.admin = get_user_model().objects.create_superuser('root', password='test-password')
        self.client = Client(enforce_csrf_checks=True)
        self.host = Host.objects.create(
            name='gamma-7', token_hash=hashlib.sha256(b'agent-token').hexdigest(), command_protocol=2,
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

        invalid_progress = Client().post(
            f'/api/agent/commands/{command_id}/result/',
            {'status': 'updating'}, content_type='application/json',
            HTTP_AUTHORIZATION='Bearer agent-token',
        )
        self.assertEqual(invalid_progress.status_code, 400)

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


    def test_individual_agent_update_requires_protocol_two(self):
        csrf = self.admin_csrf()
        url = f'/api/hosts/{self.host.pk}/commands/'
        self.host.command_protocol = 1
        self.host.save(update_fields=['command_protocol'])
        unsupported = self.client.post(
            url, {'type': 'UPDATE_AGENT'}, content_type='application/json',
            HTTP_X_CSRFTOKEN=csrf,
        )
        self.assertEqual(unsupported.status_code, 409)

        self.host.command_protocol = 2
        self.host.save(update_fields=['command_protocol'])
        response = self.client.post(
            url, {'type': 'UPDATE_AGENT'}, content_type='application/json',
            HTTP_X_CSRFTOKEN=csrf,
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['params']['target_version'], VERSION)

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


class BulkAgentUpdateTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser('bulk-root', password='test-password')
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.admin)
        self.csrf = self.client.get('/api/api-tokens/access/').json()['csrf_token']
        self.now = timezone.now()

    def make_host(self, name, protocol=2, version='26.12.11.2', online=True, active=True):
        return Host.objects.create(
            name=name, token_hash=hashlib.sha256(name.encode()).hexdigest(),
            command_protocol=protocol, agent_version=version,
            last_seen=self.now if online else self.now - timedelta(minutes=5),
            token_active=active,
        )

    def test_bulk_update_queues_only_supported_online_outdated_agents(self):
        eligible = self.make_host('gamma-7')
        self.make_host('legacy', protocol=1)
        self.make_host('offline', online=False)
        self.make_host('current', version=VERSION)
        self.make_host('revoked', active=False)

        response = self.client.post(
            '/api/agent-updates/', {}, content_type='application/json',
            HTTP_X_CSRFTOKEN=self.csrf,
        )
        self.assertEqual(response.status_code, 201)
        batch = AgentUpdateBatch.objects.get(pk=response.json()['id'])
        commands = {row.host.name: row for row in batch.commands.select_related('host')}
        self.assertEqual(commands['gamma-7'].status, 'queued')
        self.assertEqual(commands['gamma-7'].params['target_version'], VERSION)
        self.assertEqual(commands['legacy'].status, 'unsupported')
        self.assertEqual(commands['offline'].status, 'unavailable')
        self.assertEqual(commands['current'].status, 'current')
        self.assertEqual(commands['revoked'].status, 'unavailable')
        self.assertTrue(batch.active)

        duplicate = self.client.post(
            '/api/agent-updates/', {}, content_type='application/json',
            HTTP_X_CSRFTOKEN=self.csrf,
        )
        self.assertEqual(duplicate.status_code, 409)

    def test_batch_finishes_when_agent_reports_new_version(self):
        host = self.make_host('gamma-8')
        response = self.client.post(
            '/api/agent-updates/', {}, content_type='application/json',
            HTTP_X_CSRFTOKEN=self.csrf,
        )
        command = AgentCommand.objects.get(batch_id=response.json()['id'], host=host)
        command.status = 'updating'
        command.delivered_at = self.now
        command.save(update_fields=['status', 'delivered_at'])
        ingest = Client().post(
            '/api/ingest/', {
                'cpu': 1, 'ram': 2, 'swap': 0, 'disk': 3, 'rx': 0, 'tx': 0,
                'uptime': 100, 'load': 0.1, 'agent_version': VERSION,
                'command_protocol': 2,
            }, content_type='application/json',
            HTTP_AUTHORIZATION='Bearer ' + 'gamma-8',
        )
        self.assertEqual(ingest.status_code, 200)
        command.refresh_from_db()
        batch = AgentUpdateBatch.objects.get(pk=response.json()['id'])
        self.assertEqual(command.status, 'succeeded')
        self.assertFalse(batch.active)

    def test_batch_timeout_marks_stuck_nodes_failed(self):
        host = self.make_host('gamma-9')
        batch = AgentUpdateBatch.objects.create(target_version=VERSION)
        command = AgentCommand.objects.create(
            host=host, batch=batch, command_type='UPDATE_AGENT',
            params={'target_version': batch.target_version}, status='updating',
            delivered_at=self.now - timedelta(minutes=16),
        )
        response = self.client.get(f'/api/agent-updates/{batch.pk}/')
        self.assertEqual(response.status_code, 200)
        command.refresh_from_db()
        batch.refresh_from_db()
        self.assertEqual(command.status, 'failed')
        self.assertFalse(batch.active)

    def test_batch_with_no_eligible_agents_finishes_immediately(self):
        self.make_host('legacy-only', protocol=1)
        response = self.client.post(
            '/api/agent-updates/', {}, content_type='application/json',
            HTTP_X_CSRFTOKEN=self.csrf,
        )
        self.assertEqual(response.status_code, 201)
        self.assertFalse(response.json()['active'])
        self.assertEqual(response.json()['counts'], {'unsupported': 1})
