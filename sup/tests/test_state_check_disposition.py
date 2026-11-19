"""Real state-check entry point tests for typed I3 custody."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from sup.disposition.store import write_disposition


SOURCE = Path(__file__).resolve().parents[1] / 'state-check.sh'
PRODUCTION_ROOT = '/home/khalid/work/baloot-autopilot3'


class StateCheckDispositionTests(unittest.TestCase):
    def fixture(self, *, journal=True, record=True):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        state = root / 'baloot-state'
        state.mkdir()
        (root / 'bin').mkdir()
        (root / 'baloot-log.txt').touch()
        (state / 'current').write_text('')
        raw = b'7 owner decision\n'
        handled = 'ESCALATE-7.handled-telegram-10'
        (state / handled).write_bytes(raw)
        release = dict(phase='completed', handled=handled,
                       escalation_sha256=__import__('hashlib').sha256(raw).hexdigest(),
                       release_generation='3' * 64)
        if journal:
            (state / '.owner-release-7.json').write_text(json.dumps(release))
            if record:
                write_disposition(state, 7, release)
        gh = root / 'bin' / 'gh'
        gh.write_text('#!/bin/bash\nif [ -e "' + str(state / 'released') + '" ]; then echo "7 autopilot,autopilot:needs-fix"; else echo "7 autopilot,autopilot:escalated"; fi\n')
        gh.chmod(0o755)
        shutil.copytree(SOURCE.parent / 'disposition', root / 'sup' / 'disposition')
        shutil.copytree(SOURCE.parent / 'repair_projection', root / 'sup' / 'repair_projection')
        shutil.copy(SOURCE.parent / 'pr_lifecycle.py', root / 'sup' / 'pr_lifecycle.py')
        unhold = root / 'sup' / 'unhold.sh'
        unhold.write_text('#!/bin/bash\necho called >> "' + str(state / 'unhold-calls') + '"; touch "' + str(state / 'released') + '"\n')
        script = root / 'state-check.sh'
        script.write_text(SOURCE.read_text().replace(PRODUCTION_ROOT, str(root)))
        script.chmod(0o755)
        return root, state, script

    def run_check(self, root, script):
        env = dict(os.environ, PATH=str(root / 'bin') + ':' + os.environ['PATH'])
        return subprocess.run(['bash', str(script)], env=env, capture_output=True,
                              text=True, timeout=10)

    def test_valid_completed_disposition_releases_once(self):
        root, state, script = self.fixture()
        self.assertEqual(self.run_check(root, script).returncode, 0)
        self.assertEqual((state / 'unhold-calls').read_text().splitlines(), ['called'])
        self.run_check(root, script)
        self.assertEqual(len((state / 'unhold-calls').read_text().splitlines()), 1)

    def test_completed_release_produces_record_at_finish_boundary(self):
        from sup.pr_lifecycle import finish_release_locked
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            raw = b'7 owner decision\n'
            (state / 'ESCALATE-7').write_bytes(raw)
            release = dict(phase='verified', operation='continue', handled='ESCALATE-7.handled-telegram-10',
                           escalation_sha256=__import__('hashlib').sha256(raw).hexdigest(),
                           release_generation='3' * 64)
            finish_release_locked(state, 7, release)
            self.assertEqual(json.loads((state / '.disposition-7.json').read_text())['completion'], 'completed')

    def test_journaled_handled_filename_without_record_stays_held(self):
        root, state, script = self.fixture(record=False)
        self.run_check(root, script)
        self.assertFalse((state / 'unhold-calls').exists())

    def test_missing_disposition_record_stays_held(self):
        root, state, script = self.fixture(record=False)
        self.run_check(root, script)
        self.assertFalse((state / 'unhold-calls').exists())

    def test_malformed_disposition_record_stays_held(self):
        root, state, script = self.fixture(record=False)
        (state / '.disposition-7.json').write_text('{bad')
        self.run_check(root, script)
        self.assertFalse((state / 'unhold-calls').exists())

    def test_symlinked_disposition_record_stays_held(self):
        root, state, script = self.fixture(record=False)
        release = json.loads((state / '.owner-release-7.json').read_text())
        write_disposition(state, 7, release)
        external = root / 'external.json'
        external.write_text((state / '.disposition-7.json').read_text())
        (state / '.disposition-7.json').unlink()
        (state / '.disposition-7.json').symlink_to(external)
        self.run_check(root, script)
        self.assertFalse((state / 'unhold-calls').exists())

    def test_disposition_identity_generation_state_and_completion_must_match(self):
        for field, value in (('incident_id', '4' * 64),
                             ('resolution_id', '4' * 64),
                             ('tooling_generation', '4' * 64),
                             ('next_state', 'prepared'),
                             ('completion', 'pending')):
            with self.subTest(field=field):
                root, state, script = self.fixture()
                path = state / '.disposition-7.json'
                row = json.loads(path.read_text())
                row[field] = value
                path.write_text(json.dumps(row))
                self.run_check(root, script)
                self.assertFalse((state / 'unhold-calls').exists())

    def test_second_open_incident_stays_held(self):
        root, state, script = self.fixture()
        (state / 'ESCALATE-7-followup').write_text('open')
        self.run_check(root, script)
        self.assertFalse((state / 'unhold-calls').exists())

    def test_legacy_handled_without_record_logs_once(self):
        root, state, script = self.fixture(journal=False, record=False)
        self.run_check(root, script)
        self.run_check(root, script)
        log = (root / 'baloot-log.txt').read_text()
        self.assertEqual(log.count('legacy-handled-without-record'), 1)
        self.assertTrue((state / 'unhold-calls').exists())


if __name__ == '__main__':
    unittest.main()
