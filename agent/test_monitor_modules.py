import json
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from monitor_modules import configuration, docker_metrics, service_metrics, ModuleMonitor
import docker_snapshot


class ModuleTests(unittest.TestCase):
    def test_local_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'modules.json'
            self.assertEqual(configuration(path),(False,[]))
            path.write_text(json.dumps({'docker':True,'systemd':['nginx.service','nginx.service']}))
            self.assertEqual(configuration(path),(True,['nginx.service']))
            for invalid in ('--help.service','ssh.service;id','../x.service','nginx'):
                path.write_text(json.dumps({'systemd':[invalid]}))
                with self.assertRaises(ValueError):
                    configuration(path)

    def test_docker_disabled_missing_stale_and_fresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'snapshot.json'
            self.assertEqual(docker_metrics(False,path)['status'],'disabled')
            self.assertEqual(docker_metrics(True,path)['status'],'unavailable')
            path.write_text(json.dumps({'status':'ok','collected_at':int(time.time())-180,'rows':[]}))
            self.assertEqual(docker_metrics(True,path)['reason'],'snapshot_stale')
            path.write_text(json.dumps({'status':'ok','collected_at':int(time.time()),'rows':[{'name':'web','state':'running','restarts':0,'secret':'never send'}]}))
            value=docker_metrics(True,path)
            self.assertEqual(value['status'],'ok')
            self.assertNotIn('secret',value['rows'][0])
            self.assertEqual(value['rows'][0]['restarts'],0)

    @patch('monitor_modules.subprocess.run')
    def test_systemd_timeout_and_only_read(self, run):
        run.side_effect=[subprocess.CompletedProcess([],0,'LoadState=loaded\nActiveState=active\nSubState=running\nNRestarts=2\n',''),subprocess.TimeoutExpired('systemctl',2)]
        result=service_metrics(['nginx.service','other.service'])
        self.assertEqual(result['status'],'ok')
        self.assertEqual(result['rows'][0]['restarts'],2)
        self.assertEqual(result['rows'][1]['active'],'unknown')
        for call in run.call_args_list:
            self.assertIn('show',call.args[0])
            self.assertNotIn('restart',call.args[0])

    @patch('docker_snapshot.command')
    def test_docker_fixed_format_only(self, command):
        command.side_effect=['123456789abc\n',json.dumps({'id':'a'*64,'name':'/web','image':'nginx','state':'running','health':None,'started_at':'2026-01-01T00:00:00Z','restarts':0})+'\n']
        self.assertEqual(docker_snapshot.collect()[0]['name'],'web')
        args=command.call_args.args[0]
        self.assertEqual(args[:2],['inspect','--type'])
        self.assertIn('--format',args)
        self.assertNotIn('Env',docker_snapshot.FORMAT)
        self.assertNotIn('Mounts',docker_snapshot.FORMAT)
        self.assertIn('index .State', docker_snapshot.FORMAT)
        self.assertIn('Health', docker_snapshot.FORMAT)
        self.assertNotIn('.State.Health', docker_snapshot.FORMAT)

    @patch('docker_snapshot.command')
    def test_docker_inventory_is_not_silently_truncated(self, command):
        command.return_value = '\n'.join(f'{index:012x}' for index in range(docker_snapshot.MAX + 1))
        with self.assertRaises(ValueError):
            docker_snapshot.collect()
        args = command.call_args.args[0]
        self.assertEqual(args[:2], ['ps', '-a'])
        self.assertNotIn('--last', args)

    def test_initial_snapshot(self):
        monitor=ModuleMonitor()
        self.assertEqual(monitor.snapshot()['docker']['status'],'pending')
        monitor.close()
