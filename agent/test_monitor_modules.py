import contextlib
import io
import json
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from monitor_modules import configuration, docker_metrics, service_metrics, temperature_metrics, ssh_metrics, smart_metrics, update_metrics, power_metrics, ModuleMonitor
import docker_snapshot
import update_check


def sensor_tree():
    """Minimal fake /sys tree: two hwmon chips and one thermal zone."""
    directory=tempfile.TemporaryDirectory()
    tmp=Path(directory.name)
    hwmon=tmp/'hwmon'
    chip=hwmon/'hwmon0'
    chip.mkdir(parents=True)
    (chip/'name').write_text('coretemp\n')
    (chip/'temp1_input').write_text('45500\n')
    (chip/'temp1_label').write_text('Package Id 0\n')
    (chip/'temp2_input').write_text('72000\n')
    (chip/'temp3_input').write_text('-273000\n')  # faulty reading, must be skipped
    nvme=hwmon/'hwmon1'
    nvme.mkdir()
    (nvme/'name').write_text('nvme\n')
    (nvme/'temp1_input').write_text('38000\n')
    thermal=Path(tmp)/'thermal'
    zone=thermal/'thermal_zone0'
    zone.mkdir(parents=True)
    (zone/'type').write_text('x86_pkg_temp\n')
    (zone/'temp').write_text('55000\n')
    return directory, hwmon, thermal


class ModuleTests(unittest.TestCase):
    def test_local_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'modules.json'
            self.assertEqual(configuration(path),(False,[],False,False,False,False,False))
            path.write_text(json.dumps({'docker':True,'systemd':['nginx.service','nginx.service']}))
            self.assertEqual(configuration(path),(True,['nginx.service'],False,False,False,False,False))
            path.write_text(json.dumps({'docker':False,'systemd':[],'temperatures':True,'ssh':True,'smart':True,'updates':True,'power':True}))
            self.assertEqual(configuration(path),(False,[],True,True,True,True,True))
            path.write_text(json.dumps({'docker':False,'systemd':[],'power':True}))
            self.assertEqual(configuration(path),(False,[],False,False,False,False,True))
            for invalid in ('--help.service','ssh.service;id','../x.service','nginx'):
                path.write_text(json.dumps({'systemd':[invalid]}))
                with self.assertRaises(ValueError):
                    configuration(path)
            for invalid in ({'temperatures':'yes'},{'temperatures':1},{'ssh':0},{'ssh':'true'},{'smart':1},{'smart':'yes'},{'updates':1},{'updates':'yes'},{'power':1},{'power':'yes'},{'unknown':True}):
                path.write_text(json.dumps(invalid))
                with self.assertRaises(ValueError):
                    configuration(path)

    def test_temperature_metrics_reads_sysfs_without_shell(self):
        directory, hwmon, thermal = sensor_tree()
        self.addCleanup(directory.cleanup)
        value = temperature_metrics(True, hwmon, thermal)
        self.assertEqual(value['status'], 'ok')
        names = [row['name'] for row in value['rows']]
        self.assertEqual(names, ['coretemp/Package Id 0', 'coretemp/temp2', 'nvme/temp1', 'x86_pkg_temp/thermal_zone0'])
        self.assertEqual([row['temp'] for row in value['rows']], [45.5, 72.0, 38.0, 55.0])
        self.assertEqual(temperature_metrics(False, hwmon, thermal)['status'], 'disabled')

    def test_temperature_metrics_no_sensors_is_unavailable_not_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            value = temperature_metrics(True, Path(tmp)/'hwmon', Path(tmp)/'thermal')
            self.assertEqual(value['status'], 'unavailable')
            self.assertEqual(value['reason'], 'no_sensors')

    def test_temperature_metrics_missing_and_faulty_sensors_are_skipped(self):
        directory, hwmon, thermal = sensor_tree()
        self.addCleanup(directory.cleanup)
        (hwmon/'hwmon0'/'temp1_label').unlink()
        (hwmon/'hwmon1'/'temp1_input').write_text('not-a-number\n')
        (thermal/'thermal_zone0'/'temp').write_text('999000\n')  # impossible value
        value = temperature_metrics(True, hwmon, thermal)
        self.assertEqual([row['name'] for row in value['rows']], ['coretemp/temp1', 'coretemp/temp2'])
        self.assertEqual(value['rows'][0]['temp'], 45.5)

    def test_temperature_metrics_is_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            hwmon = Path(tmp)/'hwmon'
            hwmon.mkdir()
            chip = hwmon/'hwmon0'
            chip.mkdir()
            (chip/'name').write_text('many\n')
            for index in range(40):
                (chip/f'temp{index+1}_input').write_text('50000\n')
            value = temperature_metrics(True, hwmon, Path(tmp)/'thermal')
            self.assertEqual(value['status'], 'ok')
            self.assertEqual(len(value['rows']), 32)

    def test_docker_disabled_missing_stale_and_fresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'snapshot.json'
            self.assertEqual(docker_metrics(False,path)['status'],'disabled')
            self.assertEqual(docker_metrics(True,path)['status'],'unavailable')
            path.write_text(json.dumps({'status':'ok','collected_at':int(time.time())-180,'rows':[]}))
            self.assertEqual(docker_metrics(True,path)['reason'],'snapshot_stale')
            path.write_text(json.dumps({'status':'ok','collected_at':int(time.time()),'rows':[
                {'name':'web','state':'running','restarts':0,'secret':'never send',
                 'cpu_percent':12.5,'mem_usage_bytes':2**20,'mem_limit_bytes':2**30,'mem_percent':0.1,'cpu':'raw never','mem_percent_extra':1},
                {'name':'old','state':'exited','restarts':0,'cpu_percent':-1,'mem_percent':101}]}))
            value=docker_metrics(True,path)
            self.assertEqual(value['status'],'ok')
            self.assertNotIn('secret',value['rows'][0])
            self.assertEqual(value['rows'][0]['restarts'],0)
            self.assertEqual(value['rows'][0]['cpu_percent'],12.5)
            self.assertEqual(value['rows'][0]['mem_usage_bytes'],2**20)
            self.assertEqual(value['rows'][0]['mem_percent'],0.1)
            self.assertNotIn('cpu',value['rows'][0])
            self.assertNotIn('mem_percent_extra',value['rows'][0])
            # Out-of-bounds stats are dropped, not clamped.
            self.assertNotIn('cpu_percent',value['rows'][1])
            self.assertNotIn('mem_percent',value['rows'][1])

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
        command.side_effect=['123456789abc\n',json.dumps({'id':'a'*64,'name':'/web','image':'nginx','state':'running','health':None,'started_at':'2026-01-01T00:00:00Z','restarts':0})+'\n',
                             json.dumps({'name':'/web','cpu':'1.50%','mem':'12.5MiB / 1GiB','memp':'1.22%'})+'\n']
        row=docker_snapshot.collect()[0]
        self.assertEqual(row['name'],'web')
        self.assertEqual(row['cpu_percent'],1.5)
        self.assertEqual(row['mem_usage_bytes'],12.5*1024**2)
        self.assertEqual(row['mem_limit_bytes'],1024**3)
        self.assertEqual(row['mem_percent'],1.22)
        args=command.call_args.args[0]
        self.assertEqual(args[:3],['stats','--no-stream','--format'])
        self.assertIn('CPUPerc',args[3])
        for call in command.call_args_list:
            self.assertNotIn('exec',call.args[0])
        self.assertEqual(command.call_args_list[0].args[0][:2],['ps','-a'])
        self.assertEqual(command.call_args_list[1].args[0][:2],['inspect','--type'])
        self.assertNotIn('Env',docker_snapshot.FORMAT)
        self.assertNotIn('Mounts',docker_snapshot.FORMAT)
        self.assertIn('index .State', docker_snapshot.FORMAT)
        self.assertIn('Health', docker_snapshot.FORMAT)
        self.assertNotIn('.State.Health', docker_snapshot.FORMAT)

    def test_docker_size_and_percent_parsers(self):
        self.assertEqual(docker_snapshot.parse_size('12.5MiB'),int(12.5*1024**2))
        self.assertEqual(docker_snapshot.parse_size('1GiB'),1024**3)
        self.assertEqual(docker_snapshot.parse_size('512KiB'),512*1024)
        self.assertEqual(docker_snapshot.parse_size('0B'),0)
        self.assertEqual(docker_snapshot.parse_size('100MB'),100*1000**2)
        self.assertIsNone(docker_snapshot.parse_size(''))
        self.assertIsNone(docker_snapshot.parse_size('abc'))
        self.assertIsNone(docker_snapshot.parse_size(None))
        self.assertIsNone(docker_snapshot.parse_size('-1MiB'))
        self.assertIsNone(docker_snapshot.parse_size(f'{docker_snapshot.MAX_BYTES+1}GiB'))
        self.assertEqual(docker_snapshot.parse_percent('1.50%',10**6),1.5)
        self.assertEqual(docker_snapshot.parse_percent('100%',100),100.0)
        self.assertIsNone(docker_snapshot.parse_percent('100.1%',100))
        self.assertIsNone(docker_snapshot.parse_percent('x%',100))
        self.assertIsNone(docker_snapshot.parse_percent(None,100))

    @patch('docker_snapshot.command')
    def test_docker_stats_failure_keeps_inventory(self, command):
        command.side_effect=['000000000abc\n',
                             json.dumps({'id':'b'*64,'name':'/db','image':'postgres','state':'running','health':'healthy','started_at':'2026-01-01T00:00:00Z','restarts':1})+'\n',
                             subprocess.CalledProcessError(1,'docker')]
        err=io.StringIO()
        with contextlib.redirect_stderr(err):
            rows=docker_snapshot.collect()
        self.assertEqual(rows[0]['name'],'db')
        self.assertNotIn('cpu_percent',rows[0])
        # The failure is recorded in the node log (stderr of the root service), not raised.
        self.assertIn('stats unavailable',err.getvalue())
        command.side_effect=['000000000abc\n',
                             json.dumps({'id':'b'*64,'name':'/db','image':'postgres','state':'exited','health':None,'started_at':'2026-01-01T00:00:00Z','restarts':1})+'\n']
        rows=docker_snapshot.collect()
        self.assertEqual(rows[0]['state'],'exited')
        self.assertNotIn('cpu_percent',rows[0])
        # 3 calls for the first collect (ps, inspect, stats), 2 for the second (no running containers).
        self.assertEqual(command.call_count,5)

    @patch('docker_snapshot.command')
    def test_docker_stats_malformed_lines_are_skipped(self, command):
        command.side_effect=['000000000abc\n',
                             json.dumps({'id':'b'*64,'name':'/db','image':'postgres','state':'running','health':None,'started_at':'2026-01-01T00:00:00Z','restarts':0})+'\n',
                             'not json\n'+json.dumps({'name':'/db','cpu':'50%','mem':'1GiB / 2GiB','memp':'50%'})+'\n']
        rows=docker_snapshot.collect()
        self.assertEqual(rows[0]['cpu_percent'],50.0)
        self.assertEqual(rows[0]['mem_usage_bytes'],1024**3)

    @patch('docker_snapshot.command')
    def test_docker_inventory_is_not_silently_truncated(self, command):
        command.return_value = '\n'.join(f'{index:012x}' for index in range(docker_snapshot.MAX + 1))
        with self.assertRaises(ValueError):
            docker_snapshot.collect()
        args = command.call_args.args[0]
        self.assertEqual(args[:2], ['ps', '-a'])
        self.assertNotIn('--last', args)

    def test_ssh_metrics_snapshot_states(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'snapshot.json'
            self.assertEqual(ssh_metrics(False,path)['status'],'disabled')
            self.assertEqual(ssh_metrics(True,path)['status'],'unavailable')
            self.assertEqual(ssh_metrics(True,path)['reason'],'snapshot_missing')
            path.write_text(json.dumps({'status':'ok','collected_at':int(time.time())-180,'rows':[{'name':'ssh','failed':5}]}))
            self.assertEqual(ssh_metrics(True,path)['reason'],'snapshot_stale')
            path.write_text(json.dumps({'status':'unavailable','collected_at':int(time.time()),'rows':[]}))
            self.assertEqual(ssh_metrics(True,path)['reason'],'collector_unavailable')
            path.write_text(json.dumps({'status':'ok','collected_at':int(time.time()),'rows':[{'name':'ssh','failed':42,'secret':'never'}]}))
            value=ssh_metrics(True,path)
            self.assertEqual(value['status'],'ok')
            self.assertEqual(value['rows'],[{'name':'ssh','failed':42}])
            for invalid in ({'name':'ssh','failed':True},{'name':'ssh','failed':-1},{'name':'ssh','failed':'5'}):
                path.write_text(json.dumps({'status':'ok','collected_at':int(time.time()),'rows':[invalid]}))
                self.assertEqual(ssh_metrics(True,path)['reason'],'snapshot_invalid')

    def test_smart_metrics_snapshot_states(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'snapshot.json'
            self.assertEqual(smart_metrics(False,path)['status'],'disabled')
            self.assertEqual(smart_metrics(True,path)['reason'],'snapshot_missing')
            row={'name':'sda','model':'Samsung SSD 860','reallocated':4,'pending':None,'wear':92,'critical':False}
            path.write_text(json.dumps({'status':'ok','collected_at':int(time.time()),'rows':[row]}))
            value=smart_metrics(True,path)
            self.assertEqual(value['status'],'ok')
            self.assertEqual(value['rows'],[row])
            path.write_text(json.dumps({'status':'unavailable','collected_at':int(time.time()),'reason':'smartctl_missing','rows':[]}))
            self.assertEqual(smart_metrics(True,path)['reason'],'smartctl_missing')
            path.write_text(json.dumps({'status':'ok','collected_at':int(time.time())-180,'rows':[]}))
            self.assertEqual(smart_metrics(True,path)['reason'],'snapshot_stale')
            # Nullable predictors stay null; out-of-range values are nulled like docker restarts.
            path.write_text(json.dumps({'status':'ok','collected_at':int(time.time()),'rows':[{'name':'nvme0n1','model':'','reallocated':None,'pending':None,'wear':None,'critical':True}]}))
            self.assertEqual(smart_metrics(True,path)['rows'][0]['critical'],True)
            path.write_text(json.dumps({'status':'ok','collected_at':int(time.time()),'rows':[{'name':'sda','reallocated':-1,'wear':101,'critical':'yes'}]}))
            self.assertEqual(smart_metrics(True,path)['rows'],[{'name':'sda','model':'','reallocated':None,'pending':None,'wear':None,'critical':False}])
            for invalid in ({'reallocated':1},'row'):
                path.write_text(json.dumps({'status':'ok','collected_at':int(time.time()),'rows':[invalid]}))
                self.assertEqual(smart_metrics(True,path)['reason'],'snapshot_invalid')
            rows=[{'name':f'sd{chr(97+i)}'} for i in range(17)]
            path.write_text(json.dumps({'status':'ok','collected_at':int(time.time()),'rows':rows}))
            self.assertEqual(smart_metrics(True,path)['reason'],'snapshot_invalid')

    def test_initial_snapshot(self):
        monitor=ModuleMonitor()
        self.assertEqual(monitor.snapshot()['docker']['status'],'pending')
        self.assertEqual(monitor.snapshot()['temperatures']['status'],'pending')
        self.assertEqual(monitor.snapshot()['ssh']['status'],'pending')
        self.assertEqual(monitor.snapshot()['smart']['status'],'pending')
        self.assertEqual(monitor.snapshot()['updates']['status'],'pending')
        self.assertEqual(monitor.snapshot()['power']['status'],'pending')
        self.assertEqual(sorted(monitor.snapshot()),['docker','power','smart','ssh','systemd','temperatures','updates'])
        monitor.close()

    def power_tree(self, tmp):
        base = Path(tmp)/'power_supply'
        battery = base/'BAT0'
        battery.mkdir(parents=True)
        (battery/'type').write_text('Battery\n')
        (battery/'status').write_text('Discharging\n')
        (battery/'capacity').write_text('42\n')
        mains = base/'ADP1'
        mains.mkdir()
        (mains/'type').write_text('Mains\n')
        (mains/'online').write_text('0\n')
        return base

    def test_power_metrics_reads_sysfs_without_shell(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = self.power_tree(tmp)
            self.assertEqual(power_metrics(False, base)['status'], 'disabled')
            value = power_metrics(True, base)
            self.assertEqual(value['status'], 'ok')
            self.assertEqual(value['rows'], [
                {'name': 'ADP1', 'type': 'Mains', 'status': '', 'online': False},
                {'name': 'BAT0', 'type': 'Battery', 'status': 'Discharging', 'percent': 42},
            ])

    def test_power_metrics_missing_is_unavailable_not_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            value = power_metrics(True, Path(tmp)/'power_supply')
            self.assertEqual(value['status'], 'unavailable')
            self.assertEqual(value['reason'], 'no_power_supply')
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)/'power_supply'
            base.mkdir()
            self.assertEqual(power_metrics(True, base)['reason'], 'no_power_supply')

    def test_power_metrics_bounds_and_faulty_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)/'power_supply'
            for index in range(10):
                device = base/f'SUP{index}'
                device.mkdir(parents=True)
                (device/'type').write_text('USB\n')
            self.assertEqual(len(power_metrics(True, base)['rows']), 8)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)/'power_supply'
            device = base/'BAT0'
            device.mkdir(parents=True)
            (device/'type').write_text('Battery\n')
            (device/'status').write_text('Unknown\n')
            (device/'capacity').write_text('150\n')  # impossible value: no percent key
            (device/'online').write_text('maybe\n')  # not a flag: no online key
            row = power_metrics(True, base)['rows'][0]
            self.assertEqual(row, {'name': 'BAT0', 'type': 'Battery', 'status': 'Unknown'})

    def test_update_metrics_states(self):
        self.assertEqual(update_metrics(False)['status'],'disabled')
        with patch.object(update_check,'check',return_value={'status':'ok','reason':'','count':7}):
            value=update_metrics(True)
            self.assertEqual(value['status'],'ok')
            self.assertEqual(value['rows'],[{'name':'updates','count':7}])
        with patch.object(update_check,'check',return_value={'status':'ok','reason':'','count':0}):
            self.assertEqual(update_metrics(True)['rows'],[{'name':'updates','count':0}])
        with patch.object(update_check,'check',return_value={'status':'unavailable','reason':'no_package_manager','count':None}):
            value=update_metrics(True)
            self.assertEqual(value['status'],'unavailable')
            self.assertEqual(value['reason'],'no_package_manager')
        # Missing or out-of-range data must not be reported as a normal zero.
        for count in (None,-1,'5',True,10**7):
            with patch.object(update_check,'check',return_value={'status':'ok','reason':'','count':count}):
                self.assertEqual(update_metrics(True)['reason'],'invalid_count')
