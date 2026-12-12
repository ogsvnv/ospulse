import unittest
import http.client
import json
import tempfile
from pathlib import Path
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch, MagicMock
from ospulse_agent import validate_config, upload, NoRedirect, run, VERSION, interface_metrics, load_version


class AgentTests(unittest.TestCase):
    def test_installed_version_is_read_from_protected_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "version"
            path.write_text("26.12.10.1")
            self.assertEqual(load_version(path), "26.12.10.1")
            path.write_text("not-a-version")
            self.assertEqual(load_version(path), "26.12.12.1")
            path.write_text("26.02.30.1")
            self.assertEqual(load_version(path), "26.12.12.1")

    def test_legacy_config(self):
        self.assertEqual(validate_config(dict(url="https://example.com/", token="abc")),
                         dict(url="https://example.com", token="abc", interval=5))

    def test_invalid(self):
        for config in (dict(url="http://example.com", token="abc"),
                       dict(url="https://user@example.com", token="abc"),
                       dict(url="https://example.com/path", token="abc"),
                       dict(url="https://example.com", token="a\nb"),
                       dict(url="https://example.com", token="abc", interval=16),
                       dict(url="https://example.com", token="abc", interval=True)):
            with self.subTest(config=config), self.assertRaises(ValueError):
                validate_config(config)

    def test_recovery_after_incomplete_response(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'agent.json'
            path.write_text(json.dumps({'url':'https://example.com','token':'secret'}))
            output = StringIO()
            with patch.dict('os.environ', {'OSPULSE_CONFIG':str(path)}), \
                 patch('ospulse_agent.time.sleep', side_effect=[None, None, KeyboardInterrupt]), \
                 patch('ospulse_agent.collect', return_value=({'cpu':1}, None, 1)), \
                 patch('ospulse_agent.upload', side_effect=[http.client.IncompleteRead(b''), None]) as send, \
                 redirect_stdout(output):
                with self.assertRaises(KeyboardInterrupt):
                    run()
            self.assertEqual(send.call_count, 2)
            self.assertIn('Upload failed: IncompleteRead', output.getvalue())
            self.assertIn('Upload recovered', output.getvalue())
            self.assertNotIn('secret', output.getvalue())

    def test_invalid_config_types(self):
        for config in (None, [], {'url':None,'token':'abc'}, {'url':'https://example.com\\x01','token':'abc'}, {'url':'https://example.com\x01','token':'abc'}):
            with self.assertRaises(ValueError):
                validate_config(config)

    @patch('ospulse_agent.psutil.net_if_stats', return_value={})
    def test_interface_reset_and_new_interface(self, _):
        from types import SimpleNamespace
        def counters(rx, tx):
            return SimpleNamespace(bytes_recv=rx, bytes_sent=tx, errin=0, errout=0)
        rows=interface_metrics({'eth0':counters(100,50)}, {'eth0':counters(50,70),'eth1':counters(100,50)}, 2)
        self.assertIsNone(rows[0]['rx'])
        self.assertEqual(rows[0]['tx'],10)
        self.assertIsNone(rows[1]['rx'])


    def test_command_execution_is_allowlisted(self):
        from ospulse_agent import execute_command
        with patch('ospulse_agent.inventory.cache_clear') as clear:
            result = execute_command({'type': 'REFRESH_INVENTORY'})
        clear.assert_called_once()
        self.assertEqual(result['status'], 'succeeded')
        self.assertEqual(execute_command({'type': 'RUN_SHELL'})['status'], 'failed')

    def test_update_command_writes_only_a_validated_version_request(self):
        from ospulse_agent import execute_command
        real_mkstemp = tempfile.mkstemp
        with tempfile.TemporaryDirectory() as directory, \
             patch('ospulse_agent.tempfile.mkstemp', side_effect=lambda **kwargs: real_mkstemp(dir=directory)), \
             patch('ospulse_agent.os.replace') as replace:
            outcome = execute_command({
                'type': 'UPDATE_AGENT', 'params': {'target_version': '26.12.11.3'},
            })
        self.assertEqual(outcome['status'], 'updating')
        self.assertEqual(replace.call_args.args[1], Path('/run/ospulse-agent-update/target-version'))
        self.assertEqual(execute_command({
            'type': 'UPDATE_AGENT', 'params': {'target_version': 'bad'},
        })['status'], 'failed')

    def test_no_redirect(self):
        self.assertIsNone(NoRedirect().redirect_request(None,None,302,"",{}, "https://other.example"))

    @patch("ospulse_agent.urllib.request.build_opener")
    def test_upload(self, builder):
        response = builder.return_value.open.return_value.__enter__.return_value
        response.status = 200
        response.read.return_value = b'{"ok": true}'
        metrics = {"cpu": 1, "agent_version": "26.12.11.1"}
        upload(dict(url="https://example.com", token="abc"), metrics)
        request = builder.return_value.open.call_args.args[0]
        self.assertEqual(request.full_url,"https://example.com/api/ingest/")
        self.assertEqual(request.get_header("Authorization"),"Bearer abc")
        self.assertEqual(json.loads(request.data), {"cpu": 1, "agent_version": VERSION, "command_protocol": 2})
        self.assertEqual(metrics["agent_version"], "26.12.11.1")


if __name__ == "__main__":
    unittest.main()


class WebsiteClientTests(unittest.TestCase):
    def test_policy_and_expiry_checked_locally(self):
        import uuid
        import time
        from website_client import process
        job={'id':str(uuid.uuid4()),'lease':str(uuid.uuid4()),'expires':time.time()+30,
             'spec':dict(url='https://example.com',timeout=2,codes=[[200,299]],redirects=1,text='',tool='http')}
        self.assertEqual(process(job,['other.example'])['result']['error'],'policy_blocked')
        self.assertIsNone(process({**job,'expires':0},['example.com']))
        with self.assertRaises(ValueError):
            process({**job,'command':'unused'},['example.com'])
