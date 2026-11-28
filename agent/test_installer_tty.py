import os
from pathlib import Path
import shlex
import shutil
import subprocess
import time
import unittest

try:
    import pexpect
except ImportError:
    pexpect = None

SCRIPT = Path(__file__).resolve().parents[1] / 'install-agent.sh'


@unittest.skipUnless(pexpect and shutil.which('whiptail'), 'requires pexpect and whiptail')
class InstallerTTYTests(unittest.TestCase):
    def launch(self, pipeline=False, text=False, sudo=False):
        file = shlex.quote(str(SCRIPT))
        prefix = 'sudo -n ' if sudo else ''
        command = f'cat {file} | {prefix}bash -s -- --preview-menu' if pipeline else f'{prefix}bash {file} --preview-menu'
        env = dict(os.environ, TERM='xterm', OSPULSE_AGENT_TEXT='1' if text else '0')
        child = pexpect.spawn('/bin/bash', ['-c', command], env=env, encoding='utf-8',
                              dimensions=(30, 100), timeout=12)
        self.addCleanup(child.close, force=True)
        return child

    def select(self, pipeline, sudo=False):
        child = self.launch(pipeline=pipeline, sudo=sudo)
        child.expect_exact('OSPulse Agent Installer')
        time.sleep(0.25)
        child.send('\x1bOB')  # xterm application cursor down
        time.sleep(0.1)
        child.send('\r')
        child.expect_exact('MENU_SELECTION=2')
        child.expect(pexpect.EOF)

    def test_arrow_enter_direct(self):
        self.select(False)

    def test_arrow_enter_pipe(self):
        self.select(True)

    @unittest.skipUnless(shutil.which('sudo') and os.getenv('GITHUB_ACTIONS') == 'true', 'CI passwordless sudo')
    def test_sudo_pipe_fails_with_launch_instructions(self):
        child = self.launch(pipeline=True, sudo=True)
        child.expect_exact('Скачайте установщик и запустите его отдельной командой:')
        child.expect_exact('sudo bash ospulse-install-agent.sh')
        child.expect(pexpect.EOF)
        child.close()
        self.assertNotEqual(child.exitstatus, 0)

    @unittest.skipUnless(shutil.which('sudo') and os.getenv('GITHUB_ACTIONS') == 'true', 'CI passwordless sudo')
    def test_arrow_enter_sudo_direct(self):
        self.select(False, sudo=True)

    def test_up_down_tab_enter(self):
        child = self.launch()
        child.expect_exact('OSPulse Agent Installer')
        time.sleep(0.25)
        child.send('\x1bOB')
        time.sleep(0.1)
        child.send('\x1bOB')
        time.sleep(0.1)
        child.send('\x1bOA')
        time.sleep(0.1)
        child.send('\t')
        time.sleep(0.1)
        child.send('\r')
        child.expect_exact('MENU_SELECTION=2')
        child.expect(pexpect.EOF)

    def test_escape(self):
        child = self.launch(pipeline=True)
        child.expect_exact('OSPulse Agent Installer')
        time.sleep(0.25)
        child.send('\x1b')
        child.expect_exact('MENU_CANCELLED')
        child.expect(pexpect.EOF)

    def test_text_fallback(self):
        child = self.launch(pipeline=True, text=True)
        child.expect_exact('Выбор:')
        child.sendline('9')
        child.expect_exact('MENU_SELECTION=9')
        child.expect(pexpect.EOF)


class NoTerminalTests(unittest.TestCase):
    def test_preview_without_terminal(self):
        result = subprocess.run(['bash', str(SCRIPT), '--preview-menu'],
                                stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, start_new_session=True, timeout=5)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Нет интерактивного терминала', result.stderr)
