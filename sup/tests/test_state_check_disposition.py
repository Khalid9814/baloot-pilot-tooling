"""Real state-check entry point tests for typed I3 custody."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sup.disposition.store import check_i3, write_disposition


SOURCE = Path(__file__).resolve().parents[1] / 'state-check.sh'
PRODUCTION_ROOT = '/home/khalid/work/baloot-autopilot3'


class StateCheckDispositionTests(unittest.TestCase):
    def fixture(self, *, journal=True, record=True, marker=True, unhold_codes=()):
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
        if marker:
            release['disposition_custody'] = 1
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
        codefile = state / 'unhold-code-index'
        codes = list(unhold_codes)
        if codes:
            unhold.write_text('#!/bin/bash\necho called >> "' + str(state / 'unhold-calls') + '"\ni=0; [ -f "' + str(codefile) + '" ] && i=$(cat "' + str(codefile) + '")\ncodes=(' + ' '.join(map(str, codes)) + ')\nrc=${codes[$i]:-0}\necho $((i+1)) > "' + str(codefile) + '"\nif [ "$rc" = 0 ]; then touch "' + str(state / 'released') + '"; fi\nexit "$rc"\n')
        else:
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
            journal = json.loads((state / '.owner-release-7.json').read_text())
            self.assertEqual(journal['disposition_custody'], 1)
            self.assertEqual(json.loads((state / '.disposition-7.json').read_text())['completion'], 'completed')

    def test_first_terminal_release_save_already_has_disposition_custody(self):
        from sup import pr_lifecycle
        for phase in ('completed', 'unrelated'):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as directory:
                state = Path(directory)
                raw = b'7 owner decision\n'
                (state / 'ESCALATE-7').write_bytes(raw)
                record = dict(phase='verified' if phase == 'completed' else 'unrelated',
                              operation='continue', handled='ESCALATE-7.handled-telegram-10',
                              escalation_sha256=__import__('hashlib').sha256(raw).hexdigest(),
                              release_generation='3' * 64)
                saves = []
                save_release = pr_lifecycle.save_release

                def capture_save(root, pr, saved):
                    saves.append(dict(saved))
                    return save_release(root, pr, saved)

                with patch.object(pr_lifecycle, 'save_release', side_effect=capture_save):
                    pr_lifecycle.finish_release_locked(state, 7, record)
                terminal = [saved for saved in saves if saved['phase'] in ('completed', 'unrelated')]
                self.assertTrue(terminal)
                self.assertEqual(terminal[0]['phase'], phase)
                self.assertEqual(terminal[0].get('disposition_custody'), 1)

    def test_completed_legacy_generation_without_marker_rescues_once(self):
        root, state, script = self.fixture(record=False, marker=False)
        self.assertEqual(check_i3(state, 7), 'legacy')
        self.assertEqual(self.run_check(root, script).returncode, 0)
        self.assertEqual(self.run_check(root, script).returncode, 0)
        self.assertEqual((state / 'unhold-calls').read_text().splitlines(), ['called'])
        self.assertTrue((state / '.legacy-disposition-rescue-7').exists())

    def test_journaled_handled_filename_without_record_stays_held(self):
        root, state, script = self.fixture(record=False)
        self.run_check(root, script)
        self.assertFalse((state / 'unhold-calls').exists())

    def test_missing_disposition_record_stays_held(self):
        root, state, script = self.fixture(record=False)
        with self.assertRaises(FileNotFoundError):
            check_i3(state, 7)
        self.run_check(root, script)
        self.assertFalse((state / 'unhold-calls').exists())

    def test_marked_completed_disposition_is_valid(self):
        root, state, script = self.fixture()
        self.assertEqual(check_i3(state, 7), 'valid')
        self.assertEqual(self.run_check(root, script).returncode, 0)

    def test_noncanonical_disposition_custody_markers_are_refused(self):
        for marker in (0, True, 2, '1'):
            with self.subTest(marker=marker):
                root, state, script = self.fixture()
                release_path = state / '.owner-release-7.json'
                release = json.loads(release_path.read_text())
                release['disposition_custody'] = marker
                release_path.write_text(json.dumps(release))
                self.assertEqual(check_i3(state, 7), 'refuse')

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

    def test_deferred_legacy_rescue_retries_and_consumes_marker_only_after_success(self):
        root, state, script = self.fixture(journal=False, record=False, unhold_codes=(3, 0))
        self.assertEqual(self.run_check(root, script).returncode, 0)
        self.assertFalse((state / '.legacy-disposition-rescue-7').exists())
        self.assertEqual(len((state / 'unhold-calls').read_text().splitlines()), 1)
        self.assertNotIn('legacy-handled-without-record', (root / 'baloot-log.txt').read_text())
        self.assertEqual(self.run_check(root, script).returncode, 0)
        self.assertTrue((state / '.legacy-disposition-rescue-7').exists())
        self.assertEqual(len((state / 'unhold-calls').read_text().splitlines()), 2)
        self.assertEqual((root / 'baloot-log.txt').read_text().count('legacy-handled-without-record'), 1)

    def test_reconcile_repairs_disposition_after_completed_journal_crash(self):
        from sup.tests.test_owner_telegram import Telegram
        import sup.disposition.store as disposition_store
        import disposition.store as production_store
        fixture = Telegram(); fixture.setUp(); self.addCleanup(fixture.doCleanups)
        request = fixture.externally_released_continue()
        q = fixture.stored_question(request)
        binding = dict(q['release_binding'], operation='continue',
                       handled=Path(q['handled']).name,
                       release_generation=q['release_generation'], phase='verified')
        # Simulate process death after save_release(completed), before record write.
        with self.assertRaises(OSError), patch.object(disposition_store, 'write_disposition', side_effect=OSError('crash')), \
                patch.object(production_store, 'write_disposition', side_effect=OSError('crash')):
            from sup.pr_lifecycle import finish_release_locked
            finish_release_locked(fixture.state, 1726, binding)
        self.assertEqual(json.loads((fixture.state / '.owner-release-1726.json').read_text())['phase'], 'completed')
        self.assertFalse((fixture.state / '.disposition-1726.json').exists())

        with patch.object(disposition_store, 'write_disposition', side_effect=OSError('still unavailable')), \
                patch.object(production_store, 'write_disposition', side_effect=OSError('still unavailable')):
            fixture.bridge = fixture.make(); fixture.transport.updates = []
            fixture.bridge.poll_once()
        self.assertEqual(fixture.stored_question(request)['application'], 'failed')
        self.assertFalse((fixture.state / '.disposition-1726.json').exists())

        fixture.bridge = fixture.make(); fixture.transport.updates = []
        fixture.bridge.poll_once()
        self.assertEqual(fixture.stored_question(request)['application'], 'applied')
        self.assertEqual(json.loads((fixture.state / '.disposition-1726.json').read_text())['completion'], 'completed')


    def test_unrelated_terminal_crash_saves_custody_before_restart_repair(self):
        from sup.tests.test_owner_telegram import Telegram
        import pr_lifecycle
        fixture = Telegram(); fixture.setUp(); self.addCleanup(fixture.doCleanups)
        request = fixture.externally_released_continue()
        (fixture.state/'ESCALATE-1726').write_text('new unrelated incident\n')
        data = fixture.bridge.load(); q = fixture.stored_question(request)
        save = pr_lifecycle.save_release
        def crash_after_terminal_save(state, pr, journal):
            save(state, pr, journal)
            if journal['phase'] == 'unrelated': raise OSError('crash after terminal save')
        with patch.object(pr_lifecycle, 'save_release', side_effect=crash_after_terminal_save):
            with self.assertRaisesRegex(OSError, 'crash after terminal save'):
                fixture.bridge.reconcile_release(data, q, 1726)
        journal = json.loads((fixture.state/'.owner-release-1726.json').read_text())
        self.assertEqual(journal['phase'], 'unrelated')
        self.assertEqual(journal.get('disposition_custody'), 1)
        self.assertFalse((fixture.state/'.disposition-1726.json').exists())
        with self.assertRaises(FileNotFoundError): check_i3(fixture.state, 1726)

        fixture.bridge = fixture.make(); fixture.transport.updates = []
        fixture.bridge.poll_once()
        self.assertEqual(check_i3(fixture.state, 1726), 'valid')
        self.assertEqual(fixture.stored_question(request)['application'], 'release-unrelated')

    def test_unrelated_reconcile_retries_missing_disposition_before_settling(self):
        from sup.tests.test_owner_telegram import Telegram
        import sup.disposition.store as disposition_store
        import disposition.store as production_store
        fixture = Telegram(); fixture.setUp(); self.addCleanup(fixture.doCleanups)
        request = fixture.externally_released_continue()
        (fixture.state/'ESCALATE-1726').write_text('new unrelated incident\n')
        fixture.bridge = fixture.make(); fixture.transport.updates = []
        with patch.object(disposition_store, 'write_disposition', side_effect=OSError('writer unavailable')), \
                patch.object(production_store, 'write_disposition', side_effect=OSError('writer unavailable')):
            for _ in range(2):
                fixture.bridge = fixture.make(); fixture.transport.updates = []
                fixture.bridge.poll_once()
                self.assertFalse((fixture.state/'.disposition-1726.json').exists())
                self.assertNotEqual(fixture.stored_question(request)['application'], 'release-unrelated')

        fixture.bridge = fixture.make()
        fixture.bridge.poll_once()
        self.assertTrue((fixture.state/'.disposition-1726.json').is_file())
        self.assertEqual(check_i3(fixture.state, 1726), 'valid')
        self.assertEqual(fixture.stored_question(request)['application'], 'release-unrelated')


if __name__ == '__main__':
    unittest.main()
