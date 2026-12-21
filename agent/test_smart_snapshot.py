import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import smart_snapshot


ATA = {
    'device': {'name': '/dev/sda', 'model': 'Samsung SSD 860', 'serial': 'SHOULD-NOT-LEAK',
               'type': 'sat', 'protocol': 'sata'},
    'serial': 'ALSO-NOT-LEAK',
    'ata_smart_attributes': {'table': [
        {'name': 'Raw_Read_Error_Rate', 'id': 1, 'value': 100, 'worst': 100, 'thresh': 0,
         'when_failed': '', 'raw': 0},
        {'name': 'Reallocated_Sector_Ct', 'id': 5, 'value': 100, 'worst': 100, 'thresh': 0,
         'when_failed': '', 'raw': 4},
        {'name': 'Current_Pending_Sector', 'id': 197, 'value': 100, 'worst': 100, 'thresh': 0,
         'when_failed': '', 'raw': {'value': 2}},
        {'name': 'Wear_Leveling_Count', 'id': 177, 'value': 92, 'worst': 92, 'thresh': 0,
         'when_failed': '', 'raw': 800},
    ]},
}
NVME = {
    'device': {'name': '/dev/nvme0n1', 'model': 'Intel SSD', 'serial': 'SECRET'},
    'nvme_smart_health_information_log': {'temperature': 35, 'available_spare': 100,
                                          'percentage_used': 7, 'media_errors': 0,
                                          'critical_warning': 0},
}


class ParseTests(unittest.TestCase):
    def test_ata_predictors_only(self):
        row = smart_snapshot.parse(ATA)
        self.assertEqual(row, {'name': 'sda', 'model': 'Samsung SSD 860', 'reallocated': 4,
                               'pending': 2, 'wear': 92, 'critical': False})

    def test_ata_when_failed_marks_critical(self):
        data = json.loads(json.dumps(ATA))
        data['ata_smart_attributes']['table'][1]['when_failed'] = 'Old_age'
        self.assertTrue(smart_snapshot.parse(data)['critical'])

    def test_nvme_predictors(self):
        row = smart_snapshot.parse(NVME)
        self.assertEqual(row, {'name': 'nvme0n1', 'model': 'Intel SSD', 'reallocated': None,
                               'pending': None, 'wear': 93, 'critical': False})

    def test_nvme_critical_warning(self):
        data = json.loads(json.dumps(NVME))
        data['nvme_smart_health_information_log']['critical_warning'] = 4
        self.assertTrue(smart_snapshot.parse(data)['critical'])

    def test_unreadable_smart_returns_none(self):
        for data in ({}, {'device': {}}, {'device': {'name': ''}},
                     {'device': {'name': '/dev/sda'}, 'ata_smart_attributes': {'table': []}},
                     'not-a-dict', None):
            self.assertIsNone(smart_snapshot.parse(data))

    def test_device_name_sanitized(self):
        data = json.loads(json.dumps(ATA))
        data['device']['name'] = '/dev/sda\x00evil'
        self.assertIsNone(smart_snapshot.parse(data))


class DiskTests(unittest.TestCase):
    def test_allowlist_filters_non_disks(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for name in ('sda', 'nvme0n1', 'mmcblk0', 'loop0', 'dm-0', 'sr0', 'ram10', 'zram0', 'sda1'):
                (base / name).mkdir()
            with patch.object(smart_snapshot, 'BLOCK', base):
                self.assertEqual(smart_snapshot.disks(), ['mmcblk0', 'nvme0n1', 'sda'])

    def test_missing_block_directory(self):
        with patch.object(smart_snapshot, 'BLOCK', Path('/nonexistent-ospulse-test')):
            self.assertEqual(smart_snapshot.disks(), [])

    def test_disk_count_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for i in range(20):
                (base / f'sd{chr(97 + i // 26)}{chr(97 + i % 26)}').mkdir(parents=True, exist_ok=True)
            with patch.object(smart_snapshot, 'BLOCK', base):
                self.assertLessEqual(len(smart_snapshot.disks()), smart_snapshot.MAX_DISKS)


class CollectTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.base = Path(self.directory.name)
        for name in ('sda', 'nvme0n1'):
            (self.base / name).mkdir()
        patcher = patch.object(smart_snapshot, 'BLOCK', self.base)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_missing_smartctl_is_unavailable(self):
        with patch.object(smart_snapshot, 'smartctl_path', return_value=None):
            self.assertEqual(smart_snapshot.collect(), ('unavailable', 'smartctl_missing', []))

    def test_collect_reads_only_smart_disks(self):
        def fake_command(smartctl, args):
            if args[0] == '/dev/sda':
                return json.dumps(ATA).encode()
            raise FileNotFoundError(args[0])
        with patch.object(smart_snapshot, 'smartctl_path', return_value='/usr/sbin/smartctl'), \
             patch.object(smart_snapshot, 'command', side_effect=fake_command):
            status, reason, rows = smart_snapshot.collect()
        self.assertEqual((status, reason), ('ok', ''))
        self.assertEqual([row['name'] for row in rows], ['sda'])

    def test_no_readable_disks_is_unavailable(self):
        with patch.object(smart_snapshot, 'smartctl_path', return_value='/usr/sbin/smartctl'), \
             patch.object(smart_snapshot, 'command', side_effect=FileNotFoundError):
            self.assertEqual(smart_snapshot.collect(), ('unavailable', 'no_smart_data', []))

    def test_command_is_readonly_smartctl_invocation(self):
        with patch.object(smart_snapshot.subprocess, 'run') as run:
            run.return_value.stdout = b'{}'
            smart_snapshot.command('/usr/sbin/smartctl', ['/dev/sda'])
            argv = run.call_args.args[0]
        self.assertEqual(argv[:5], ['/usr/sbin/smartctl', '-j', '-n', 'standby', '-A'])
        self.assertEqual(argv[5], '/dev/sda')
        self.assertNotIn('check', run.call_args.kwargs)  # exit code must not abort parsing


class MainTests(unittest.TestCase):
    def test_main_writes_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp)
            (runtime / 'sda').mkdir()
            with patch.object(smart_snapshot, 'DIRECTORY', runtime), \
                 patch.object(smart_snapshot, 'BLOCK', runtime), \
                 patch.object(smart_snapshot, 'smartctl_path', return_value='/usr/sbin/smartctl'), \
                 patch.object(smart_snapshot, 'command', return_value=json.dumps(ATA).encode()), \
                 patch.object(smart_snapshot.os, 'chown'), \
                 patch.object(smart_snapshot.grp, 'getgrnam') as group:
                group.return_value.gr_gid = 0
                smart_snapshot.main()
                data = json.loads((runtime / 'snapshot.json').read_text())
            self.assertEqual(data['status'], 'ok')
            self.assertEqual(data['rows'][0]['name'], 'sda')
            self.assertNotIn('SHOULD-NOT-LEAK', json.dumps(data))


if __name__ == '__main__':
    unittest.main()