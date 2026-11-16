"""Tooling pilot slot: pause, idle and claim-failure paths never touch work."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'sup/engine/tooling-pilot.sh'


class ToolingPilot(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(subprocess.run, ['rm', '-rf', str(self.tmp)])
        home = self.tmp / 'home'
        profiles = self.tmp / 'profiles'; profiles.mkdir()
        (profiles / 'testp.env').write_text(
            'PILOT_PROFILE_NAME=testp\nPILOT_PRODUCT_REPO=example/repo\n'
            f'PILOT_PRODUCT_DIR={home}/product\nPILOT_HOME={home}\n'
            f'PILOT_STATE_DIR={home}/state\nPILOT_LOG_FILE={home}/pilot.log\n')
        self.state = home / 'state'; self.log = home / 'pilot.log'
        bins = self.tmp / 'bin'; bins.mkdir()
        self.calls = self.tmp / 'calls'
        for name in ('gh', 'codex'):
            stub = bins / name
            stub.write_text('#!/bin/bash\necho "%s $*" >> "$TEST_CALLS"\n'
                            'case "$*" in "issue list"*) printf "%%s" "$TEST_ISSUE" ;; '
                            '"issue view"*) printf "%%s" "${TEST_STILL_READY:-true}" ;; '
                            '"issue edit"*) exit "${TEST_EDIT_RC:-0}" ;; esac\n' % name)
            stub.chmod(0o755)
        self.env = dict(os.environ, PATH=f'{bins}:{os.environ["PATH"]}', PILOT_PROFILE='testp',
                        PILOT_PROFILE_DIR=str(profiles), PILOT_MIN_MEM_MB='0',
                        TEST_CALLS=str(self.calls), TEST_ISSUE='')

    def run_slot(self, **extra):
        return subprocess.run(['bash', str(SCRIPT)], env=dict(self.env, **extra),
                              capture_output=True, text=True, timeout=60)

    def calls_made(self):
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    def check_changed_paths(self, issue, changed):
        source = SCRIPT.read_text()
        start = source.index("SCOPE_REASON=$(python3 -I -B -c '") + len("SCOPE_REASON=$(python3 -I -B -c '")
        end = source.index("\n' \"$RUN/issue.md\" <<< \"$CHANGED\")", start)
        code = source[start:end]
        issue_path = self.tmp / 'issue.md'; issue_path.write_text(issue)
        return subprocess.run(['python3', '-I', '-B', '-c', code, str(issue_path)],
                              input=changed, capture_output=True, text=True, timeout=10).stdout.strip()

    def test_allowed_list_rejects_outside_file(self):
        self.assertEqual(self.check_changed_paths('## Allowed files\n- `a.txt`\n',
                                                  'a.txt\nb.txt\n'),
                         'touched a file outside the allowed list: b.txt')

    def test_allowed_list_accepts_listed_file(self):
        self.assertEqual(self.check_changed_paths('## Allowed files\n- `a.txt`\n', 'a.txt\n'), '')

    def test_absent_allowed_list_preserves_scope_behavior(self):
        self.assertEqual(self.check_changed_paths('## Why\nDo work.\n', 'a.txt\nb.txt\n'), '')

    def test_bytecode_path_is_rejected(self):
        self.assertEqual(self.check_changed_paths('## Allowed files\n- `x/__pycache__/m.cpython-312.pyc`\n',
                                                  'x/__pycache__/m.cpython-312.pyc\n'),
                         'bytecode or cache file in the change: x/__pycache__/m.cpython-312.pyc')

    def test_stop_file_pauses_without_any_github_call(self):
        self.state.mkdir(parents=True); (self.state / 'STOP').touch()
        result = self.run_slot()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls_made(), [])
        self.assertIn('STOP present', self.log.read_text())

    def test_no_ready_issue_is_idle(self):
        result = self.run_slot()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any(c.startswith('codex') for c in self.calls_made()))
        self.assertFalse(any('issue edit' in c for c in self.calls_made()))
        self.assertIn('idle', self.log.read_text())

    def test_failed_claim_does_not_start_work_or_mark_failure(self):
        result = self.run_slot(TEST_ISSUE='7', TEST_EDIT_RC='1')
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls_made()
        self.assertFalse(any(c.startswith('codex') for c in calls))
        self.assertFalse(any('issue edit' in c and '--add-label pilot:failed' in c for c in calls))
        self.assertFalse(any('issue comment' in c for c in calls))
        self.assertIn('claim #7 failed', self.log.read_text())

    def test_stale_search_result_is_not_claimed(self):
        result = self.run_slot(TEST_ISSUE='7', TEST_STILL_READY='false')
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls_made()
        self.assertFalse(any('issue edit' in c for c in calls))
        self.assertFalse(any(c.startswith('codex') for c in calls))
        self.assertIn('no longer ready', self.log.read_text())

    def test_only_owner_approved_models_are_accepted(self):
        result = self.run_slot(PILOT_CODEX_MODEL='gpt-6.1-sol', TEST_ISSUE='7')
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(self.calls_made(), [])
        self.assertIn('only the owner-approved model family is allowed', self.log.read_text())

    def test_low_memory_skips(self):
        result = self.run_slot(PILOT_MIN_MEM_MB='99999999')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls_made(), [])
        self.assertIn('low memory', self.log.read_text())


if __name__ == '__main__':
    unittest.main()
