import subprocess
import unittest
from unittest.mock import patch
import update_check


def completed(returncode, stdout=''):
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr='')


class UpdateCheckTests(unittest.TestCase):
    def test_apt_counts_upgradable_lines_only(self):
        stdout = ('Listing...\n'
                  'libfoo/noble 1.2.3-1build1 amd64 [upgradable from: 1.2.2]\n'
                  'bar/noble 0.9-1 amd64 [upgradable from: 0.8]\n')
        self.assertEqual(update_check.apt_count(completed(0, stdout)), 2)
        self.assertEqual(update_check.apt_count(completed(0, 'Listing...\n')), 0)
        # A failing query must not be reported as zero updates.
        self.assertIsNone(update_check.apt_count(completed(100, 'E: ...')))

    def test_dnf_exit_codes_and_noise_filtering(self):
        self.assertEqual(update_check.dnf_count(completed(0)), 0)
        stdout = ('Last metadata expiration check: 0:10:00 ago on Mon.\n'
                  'bash              x86_64        5.2.26-3.fc40\n'
                  'kernel-core       x86_64        6.8.9-300.fc40\n')
        self.assertEqual(update_check.dnf_count(completed(100, stdout)), 2)
        # Exit codes other than 0/100 are failures, not "no updates".
        self.assertIsNone(update_check.dnf_count(completed(1, 'error')))
        self.assertIsNone(update_check.dnf_count(completed(101, 'partial')))

    def test_pacman_counts_nonempty_lines(self):
        stdout = 'bash 5.2.026-1 -> 5.2.028-1\nlinux 6.8-1 -> 6.9-1\n'
        self.assertEqual(update_check.pacman_count(completed(0, stdout)), 2)
        self.assertEqual(update_check.pacman_count(completed(0, '')), 0)
        self.assertIsNone(update_check.pacman_count(completed(2, 'error: could not lock')))

    def test_manager_detection_order(self):
        with patch.object(update_check.shutil,'which',side_effect=lambda name: '/usr/bin/'+name if name in ('dnf','yum') else None):
            argv, parse = update_check.manager()
            self.assertEqual(argv[0], '/usr/bin/dnf')
            self.assertIs(parse, update_check.dnf_count)
        with patch.object(update_check.shutil,'which',return_value=None):
            argv, parse = update_check.manager()
            self.assertIsNone(argv)
            self.assertIsNone(parse)

    def test_check_now_unavailable_without_manager(self):
        with patch.object(update_check.shutil,'which',return_value=None):
            result = update_check.check_now()
        self.assertEqual(result['status'], 'unavailable')
        self.assertEqual(result['reason'], 'no_package_manager')

    def test_check_now_handles_command_failures(self):
        with patch.object(update_check.shutil,'which',return_value='/usr/bin/apt'), \
             patch.object(update_check.subprocess,'run',side_effect=OSError('boom')):
            result = update_check.check_now()
        self.assertEqual(result['status'], 'unavailable')
        self.assertEqual(result['reason'], 'check_failed')
        # A timeout must also be a failure, not a zero counter.
        with patch.object(update_check.shutil,'which',return_value='/usr/bin/apt'), \
             patch.object(update_check.subprocess,'run',side_effect=subprocess.TimeoutExpired(cmd='apt', timeout=60)):
            result = update_check.check_now()
        self.assertEqual(result['reason'], 'check_failed')

    def test_check_caches_result_within_ttl(self):
        update_check.reset_cache()
        self.addCleanup(update_check.reset_cache)
        with patch.object(update_check,'check_now',return_value={'status':'ok','reason':'','count':3}) as check_now, \
             patch.object(update_check.time,'monotonic',side_effect=[0.0, 1.0, update_check.CACHE_SECONDS]):
            first = update_check.check()
            self.assertEqual(first['count'], 3)
            self.assertEqual(update_check.check()['count'], 3)  # served from cache
            self.assertEqual(check_now.call_count, 1)
            expired = update_check.check()  # TTL elapsed, rechecked
            self.assertEqual(check_now.call_count, 2)
            self.assertEqual(expired['count'], 3)

    def test_check_never_installs_anything(self):
        # The executed argv must come from the fixed manager table only.
        with patch.object(update_check.shutil,'which',return_value='/usr/bin/apt'), \
             patch.object(update_check.subprocess,'run',return_value=completed(0,'Listing...\n')) as run:
            update_check.check_now()
        argv = run.call_args.args[0]
        self.assertEqual(argv, ['/usr/bin/apt','list','--upgradable'])


if __name__ == '__main__':
    unittest.main()