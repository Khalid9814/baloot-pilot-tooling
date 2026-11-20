import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ENTRY = Path(__file__).resolve().parents[1] / 'plan-reminders.py'
HOLDER = {'path': 'x', 'slice_id': 'slice-x', 'acquired': '2026-01-01T00:00:00Z', 'pr': 123}
REMINDER = {'holder': HOLDER, 'created': '2026-01-02T00:00:00Z', 'action': 'publish',
            'frozen_path': 'x', 'frozen_slices': ['slice-y']}


class RecordBounds(unittest.TestCase):
    def setup_case(self):
        td = tempfile.TemporaryDirectory()
        base = Path(td.name)
        locks, state, bindir = base/'locks', base/'state', base/'bin'
        locks.mkdir(); state.mkdir(); bindir.mkdir()
        (locks/'item.reminder').write_text(json.dumps(REMINDER)+'\n')
        (locks/'item.json').write_text(json.dumps(HOLDER)+'\n')
        (locks/'item.published').write_text('{}\n')
        ghlog, wakelog = base/'gh.log', base/'wake.log'
        gh = bindir/'gh'; gh.write_text(f'#!/bin/sh\necho call >> "{ghlog}"\necho "[[]]"\n'); gh.chmod(0o755)
        wake = bindir/'systemd-run'; wake.write_text(f'#!/bin/sh\necho call >> "{wakelog}"\n'); wake.chmod(0o755)
        env = dict(os.environ, PATH=str(bindir)+os.pathsep+os.environ['PATH'], TMPDIR=td.name,
                   BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='0')
        return td, base, locks, state, ghlog, wakelog, env

    def invoke(self, case, timeout=5):
        _, _, locks, state, _, _, env = case
        return subprocess.run([sys.executable, '-B', str(ENTRY), '--locks', str(locks), '--state', str(state)],
                              env=env, capture_output=True, timeout=timeout)

    def quiet(self, case):
        self.assertFalse(case[4].exists() and case[4].read_text())
        self.assertFalse(case[5].exists() and case[5].read_text())

    def refuse(self, case, timeout=5):
        try:
            result = self.invoke(case, timeout)
        except subprocess.TimeoutExpired:
            self.fail('record read blocked on special file')
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.quiet(case)

    def test_symlinked_reminder_holder_and_receipt_refuse_without_external_calls(self):
        for name in ('item.reminder', 'item.json', 'item.published'):
            with self.subTest(name=name):
                c = self.setup_case(); _, base, locks, *_ = c
                external = base/'external'; external.write_text(json.dumps(REMINDER if name.endswith('reminder') else HOLDER))
                (locks/name).unlink(); (locks/name).symlink_to(external)
                self.refuse(c); c[0].cleanup()

    def test_directory_and_fifo_records_refuse_without_external_calls(self):
        c = self.setup_case(); p = c[2]/'item.reminder'; p.unlink(); p.mkdir()
        self.refuse(c); c[0].cleanup()
        for name in ('item.reminder', 'item.json', 'item.published'):
            c = self.setup_case(); p = c[2]/name; p.unlink(); os.mkfifo(p)
            self.refuse(c, 2); c[0].cleanup()

    def test_over_limit_records_refuse_without_external_calls(self):
        for name, data in (('item.reminder', json.dumps(REMINDER)), ('item.json', json.dumps(HOLDER)),
                           ('item.published', '{}')):
            c = self.setup_case(); (c[2]/name).write_text(data+' '* (512*1024))
            self.refuse(c); c[0].cleanup()

    def test_malformed_records_refuse_without_external_calls(self):
        for name in ('item.reminder', 'item.json', 'item.published'):
            c = self.setup_case(); (c[2]/name).write_text('{')
            self.refuse(c); c[0].cleanup()

    def test_dangling_published_symlink_refuses_without_external_calls(self):
        c = self.setup_case(); p = c[2]/'item.published'; p.unlink(); p.symlink_to(c[1]/'missing')
        self.refuse(c); c[0].cleanup()

    def test_valid_records_use_real_bridge_and_wake_once(self):
        c = self.setup_case(); result = self.invoke(c)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(c[4].read_text().splitlines(), ['call', 'call'])
        self.assertEqual(c[5].read_text().splitlines(), ['call'])
        c[0].cleanup()


if __name__ == '__main__':
    unittest.main()
