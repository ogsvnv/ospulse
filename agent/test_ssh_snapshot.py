import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ssh_snapshot


FAILURES = (
    'Dec 21 10:00:01 host sshd[123]: Failed password for invalid user admin from 203.0.113.9 port 4022 ssh2\n',
    'Dec 21 10:00:02 host sshd[124]: Invalid user root from 203.0.113.10 port 4024 ssh2\n',
    'Dec 21 10:00:03 host sshd[125]: Failed password for ogsvnv from 203.0.113.11 port 4026 ssh2\n',
)
NORMAL = (
    'Dec 21 10:01:00 host sshd[130]: Accepted publickey for ogsvnv from 198.51.100.7 port 5000 ssh2\n',
    'Dec 21 10:01:01 host systemd[1]: Started Session 42 of user ogsvnv.\n',
)


class ScanTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.log = Path(self.directory.name) / 'auth.log'

    def test_counts_only_failure_markers(self):
        self.log.write_text(''.join(NORMAL + FAILURES))
        delta, inode, offset = ssh_snapshot.scan(self.log, None, 0)
        self.assertEqual(delta, 3)
        self.assertEqual(offset, self.log.stat().st_size)
        self.assertIsInstance(inode, int)

    def test_incremental_scan_counts_only_new_lines(self):
        self.log.write_text(''.join(FAILURES))
        delta, inode, offset = ssh_snapshot.scan(self.log, None, 0)
        self.assertEqual(delta, 3)
        with self.log.open('a') as stream:
            stream.write(NORMAL[0])
            stream.write(FAILURES[0])
        delta, inode, offset = ssh_snapshot.scan(self.log, inode, offset)
        self.assertEqual(delta, 1)
        delta, inode, offset = ssh_snapshot.scan(self.log, inode, offset)
        self.assertEqual(delta, 0)

    def test_truncation_rescans_from_start(self):
        self.log.write_text(''.join(FAILURES))
        _, inode, offset = ssh_snapshot.scan(self.log, None, 0)
        self.log.write_text(FAILURES[1])  # rotation-like truncation
        delta, inode, offset = ssh_snapshot.scan(self.log, inode, offset)
        self.assertEqual(delta, 1)

    def test_inode_change_rescans(self):
        self.log.write_text(''.join(FAILURES))
        _, inode, offset = ssh_snapshot.scan(self.log, None, 0)
        other = Path(self.directory.name) / 'rotated.log'
        other.write_text(''.join(NORMAL))
        import os
        os.replace(other, self.log)  # new inode
        delta, new_inode, offset = ssh_snapshot.scan(self.log, inode, offset)
        self.assertEqual(delta, 0)
        self.assertNotEqual(new_inode, inode)

    def test_partial_trailing_line_is_deferred(self):
        self.log.write_text(FAILURES[0] + 'Dec 21 10:02:00 host sshd[140]: Failed pass')
        delta, inode, offset = ssh_snapshot.scan(self.log, None, 0)
        self.assertEqual(delta, 1)  # partial line not counted yet
        self.assertLess(offset, self.log.stat().st_size)
        with self.log.open('a') as stream:
            stream.write('cepted password for user from 203.0.113.12 port 1 ssh2\n')
        delta, inode, offset = ssh_snapshot.scan(self.log, inode, offset)
        self.assertEqual(delta, 0)  # completed line carries no failure marker
        self.assertEqual(offset, self.log.stat().st_size)

    def test_missing_file_reports_no_inode(self):
        delta, inode, offset = ssh_snapshot.scan(Path(self.directory.name) / 'missing.log', None, 5)
        self.assertEqual((delta, inode), (0, None))


class CollectTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.log = Path(self.directory.name) / 'auth.log'
        patcher = patch.object(ssh_snapshot, 'LOGS', (self.log, Path(self.directory.name) / 'secure'))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_collect_accumulates_and_persists_state(self):
        self.log.write_text(''.join(FAILURES))
        count, state = ssh_snapshot.collect({})
        self.assertEqual(count, 3)
        self.assertEqual(state['count'], 3)
        count, state = ssh_snapshot.collect(state)
        self.assertEqual(count, 3)  # no new lines
        with self.log.open('a') as stream:
            stream.write(FAILURES[0])
        count, state = ssh_snapshot.collect(state)
        self.assertEqual(count, 4)

    def test_collect_without_any_log_raises(self):
        with self.assertRaises(FileNotFoundError):
            ssh_snapshot.collect({})

    def test_collect_ignores_corrupt_state_fields(self):
        self.log.write_text(FAILURES[0])
        count, state = ssh_snapshot.collect({'count': 'bad', 'files': {'x': 1}, str(self.log): {'inode': 'x', 'offset': -3}})
        self.assertEqual(count, 1)
        self.assertIn(str(self.log), state['files'])


class MainTests(unittest.TestCase):
    def test_main_writes_snapshot_and_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            log = root / 'auth.log'
            log.write_text(''.join(FAILURES))
            runtime = root / 'run'
            runtime.mkdir()
            with patch.object(ssh_snapshot, 'LOGS', (log,)), \
                 patch.object(ssh_snapshot, 'DIRECTORY', runtime), \
                 patch.object(ssh_snapshot, 'STATE', runtime / 'state.json'), \
                 patch.object(ssh_snapshot.os, 'chown'), \
                 patch.object(ssh_snapshot.grp, 'getgrnam') as group:
                group.return_value.gr_gid = 0
                ssh_snapshot.main()
                snapshot = json.loads((runtime / 'snapshot.json').read_text())
                self.assertEqual(snapshot['status'], 'ok')
                self.assertEqual(snapshot['rows'], [{'name': 'ssh', 'failed': 3}])
                ssh_snapshot.main()
                snapshot = json.loads((runtime / 'snapshot.json').read_text())
                self.assertEqual(snapshot['rows'][0]['failed'], 3)  # cumulative, no double count

    def test_main_without_logs_is_unavailable(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = Path(directory)
            with patch.object(ssh_snapshot, 'LOGS', (Path(directory) / 'absent.log',)), \
                 patch.object(ssh_snapshot, 'DIRECTORY', runtime), \
                 patch.object(ssh_snapshot, 'STATE', runtime / 'state.json'), \
                 patch.object(ssh_snapshot.os, 'chown'), \
                 patch.object(ssh_snapshot.grp, 'getgrnam') as group:
                group.return_value.gr_gid = 0
                ssh_snapshot.main()
                snapshot = json.loads((runtime / 'snapshot.json').read_text())
                self.assertEqual(snapshot['status'], 'unavailable')


if __name__ == '__main__':
    unittest.main()