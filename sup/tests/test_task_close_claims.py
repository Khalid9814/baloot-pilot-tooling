"""Exact PR-claim CAS/replay units using explicit trusted central storage.

Actual reserve, actual v2 claim and actual local drain create holder evidence.
Terminal provider identity below is a declared storage fixture for this narrow
retirement unit, never positive provider/Completion/full Issue21 acceptance.
"""
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from task_custody import reserve_task as reserve
from task_close import claims, publishers, records
from sup.tests import task_source_controller
from repair_lifecycle.records import digest


class TaskCloseClaims(unittest.TestCase):
    def setUp(self):
        self.source_fd=task_source_controller.hold(self)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / 'state'
        self.state.mkdir()
        self.task = reserve(self.state, 'TASK_CODE: CLAIM\n', 'khalidWorks', os.getpid())
        self.assertEqual(self.task.get('effect_protocol'), 'task-publication-v1')
        with records.locked(self.state):
            self.task.update(pr=7, phase='bound')
            records.save(self.state / 'task-leases/CLAIM.json', self.task)
        result = subprocess.run(['bash', str(SUP / 'claim.sh'), 'claim-task-repair-v2', '7',
                                 'khalidWorks', str(os.getpid())],
                                env=dict(os.environ, BALOOT_STATE=str(self.state)),
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.directory = self.state / 'claimlock-7'
        self.generation = result.stdout.strip()

    def files(self):
        return {path.name: path.read_bytes() for path in self.directory.iterdir()}

    def closing(self):
        with records.locked(self.state):
            drain = publishers.drain(self.state, self.task, 7)
            before = claims.capture(self.state, self.task, drain, 7)
            identity = dict(repo='Khalid9814/baloot-platform', task_code='CLAIM',
                            generation=self.task['generation'], packet_sha256=records.packet(self.task),
                            pr=7, branch=self.task['branch'], head='b' * 40,
                            base_repo='Khalid9814/baloot-platform', base_ref='main',
                            terminal='merged', merge_sha='c' * 40)
            event_id = digest(identity)
            event = dict(schema='task-terminal-event/v1', id=event_id, identity=identity,
                         task_before=copy.deepcopy(self.task), claim_before=before)
            records.save(records.event_path(self.state, event_id), event)
            records.save(records.journal_path(self.state, event_id),
                         dict(schema='task-terminal-close/v1', event_id=event_id, phase='closing', drain=drain))
            records.save(self.state / 'task-leases/CLAIM.json',
                         dict(self.task, phase='closing', terminal_event=event_id))
        self.event = event
        return event

    def retire(self, event=None):
        with records.locked(self.state):
            return claims.retire(self.state, event or self.event)

    def intent(self):
        return self.state / '.task-close/claim-retirements' / (self.event['id'] + '.json')

    def test_actual_typed_claim_capture_records_every_exact_preimage(self):
        original = self.files()
        self.closing()
        before = self.event['claim_before']
        self.assertEqual(before['schema'], 'task-pr-claim-snapshot/v1')
        self.assertEqual(before['generation'], self.generation)
        self.assertEqual(set(before['files']), set(original))
        self.assertEqual(before['directory']['inode'], self.directory.stat().st_ino)
        for name, value in before['files'].items():
            self.assertEqual(bytes.fromhex(value['hex']), original[name])
            self.assertEqual(value['sha256'], hashlib.sha256(original[name]).hexdigest())

    def test_exact_claim_retirement_is_durable_and_idempotent_while_holder_alive(self):
        self.closing()
        self.assertEqual(self.event['claim_before']['generation'], self.generation)
        result = self.retire()
        self.assertEqual(result['status'], 'retired')
        self.assertFalse(self.directory.exists())
        self.assertEqual(json.loads(self.intent().read_bytes())['phase'], 'done')
        self.assertEqual(self.retire()['status'], 'absent')
        self.assertEqual(self.task['identity']['pid'], os.getpid())
        os.kill(os.getpid(), 0)  # real original holder remains alive; no fake death proof

    def test_capture_absent_claim_and_preserve_later_new_claim(self):
        shutil.rmtree(self.directory)  # explicit private expected-absence precondition
        self.closing()
        self.assertIsNone(self.event['claim_before'])
        self.assertEqual(self.retire()['status'], 'absent')
        self.directory.mkdir()
        replacement = self.directory / 'generation'
        replacement.write_text('f' * 32 + '\n')
        with self.assertRaisesRegex(ValueError, 'no-owned-snapshot'):
            self.retire()
        self.assertEqual(replacement.read_text(), 'f' * 32 + '\n')

    def test_unknown_files_are_held_before_capture_without_deletion(self):
        (self.directory / 'independent-owner-hold').write_text('retain owner authority')
        original = self.files()
        with records.locked(self.state):
            drain = publishers.drain(self.state, self.task, 7)
            with self.assertRaisesRegex(ValueError, 'unknown-files-held'):
                claims.capture(self.state, self.task, drain, 7)
        self.assertEqual(self.files(), original)

    def test_capability_receipt_must_be_in_actual_drain(self):
        original = self.files()
        with records.locked(self.state):
            drain = publishers.drain(self.state, self.task, 7)
            drain['receipts'] = []
            with self.assertRaisesRegex(ValueError, 'exact-capability-drain-required'):
                claims.capture(self.state, self.task, drain, 7)
        self.assertEqual(self.files(), original)

    def test_changed_uuid_or_member_before_intent_preserves_entire_claim(self):
        self.closing()
        generation = self.directory / 'generation'
        generation.write_text('f' * 32 + '\n')
        original = self.files()
        with self.assertRaisesRegex(ValueError, 'before-image-conflict'):
            self.retire()
        self.assertEqual(self.files(), original)
        self.assertFalse(self.intent().exists())

    def interrupt(self):
        real = os.unlink
        deleted = []
        def crash(name, *args, **kwargs):
            if kwargs.get('dir_fd') is not None:
                if len(deleted) == 2:
                    raise OSError('simulated crash between exact claim member deletes')
                deleted.append(str(name))
            return real(name, *args, **kwargs)
        with patch('task_close.claims.os.unlink', side_effect=crash):
            with self.assertRaises(OSError):
                self.retire()
        self.assertEqual(len(deleted), 2)
        self.assertNotIn('generation', deleted)
        self.assertTrue((self.directory / 'generation').exists())
        self.assertEqual(json.loads(self.intent().read_bytes())['phase'], 'prepared')

    def test_partial_delete_replays_only_unchanged_remaining_preimages(self):
        self.closing()
        self.interrupt()
        self.assertLess(len(self.files()), len(claims.FILES))
        result = self.retire()
        self.assertEqual(result['status'], 'retired')
        self.assertFalse(self.directory.exists())
        self.assertEqual(json.loads(self.intent().read_bytes())['phase'], 'done')

    def test_replay_changed_remaining_member_deletes_nothing_further(self):
        self.closing()
        self.interrupt()
        (self.directory / 'purpose').write_text('foreign-purpose\n')
        remaining = self.files()
        with self.assertRaisesRegex(ValueError, 'replay-member-conflict'):
            self.retire()
        self.assertEqual(self.files(), remaining)
        self.assertEqual(json.loads(self.intent().read_bytes())['phase'], 'prepared')

    def test_replay_additional_file_is_held_and_never_glob_cleaned(self):
        self.closing()
        self.interrupt()
        (self.directory / 'new-owner-evidence').write_text('must survive')
        remaining = self.files()
        with self.assertRaisesRegex(ValueError, 'unknown-files-held'):
            self.retire()
        self.assertEqual(self.files(), remaining)

    def test_directory_replacement_after_partial_delete_is_preserved(self):
        self.closing()
        self.interrupt()
        self.directory.rename(self.state / 'retained-original-claim')
        self.directory.mkdir()
        (self.directory / 'generation').write_text('f' * 32 + '\n')
        remaining = self.files()
        with self.assertRaisesRegex(ValueError, 'directory-replaced-held'):
            self.retire()
        self.assertEqual(self.files(), remaining)

    def test_crash_after_final_uuid_unlink_before_rmdir_replays_empty_original_dir(self):
        self.closing()
        with patch('task_close.claims.os.rmdir', side_effect=OSError('simulated pre-rmdir crash')):
            with self.assertRaises(OSError):
                self.retire()
        self.assertTrue(self.directory.is_dir())
        self.assertEqual(self.files(), {})
        self.assertEqual(json.loads(self.intent().read_bytes())['phase'], 'prepared')
        self.assertEqual(self.retire()['status'], 'retired')
        self.assertFalse(self.directory.exists())

    def test_missing_generation_with_other_members_is_not_own_replay_progress(self):
        self.closing()
        self.interrupt()
        (self.directory / 'generation').unlink()
        remaining = self.files()
        with self.assertRaisesRegex(ValueError, 'generation-missing-before-final-step'):
            self.retire()
        self.assertEqual(self.files(), remaining)

    def test_new_task_generation_defeats_old_claim_retirement_intent(self):
        self.closing()
        self.interrupt()
        current = records.task(self.state, 'CLAIM')
        records.save(self.state / 'task-leases/CLAIM.json', dict(current, generation='f' * 32))
        remaining = self.files()
        with self.assertRaisesRegex(ValueError, 'task-conflict'):
            self.retire()
        self.assertEqual(self.files(), remaining)

    def test_done_intent_never_deletes_recreated_claim(self):
        self.closing()
        self.retire()
        self.directory.mkdir()
        (self.directory / 'generation').write_text('f' * 32 + '\n')
        remaining = self.files()
        with self.assertRaisesRegex(ValueError, 'replacement-after-done-held'):
            self.retire()
        self.assertEqual(self.files(), remaining)

    def test_caller_modified_event_or_missing_drain_is_not_retirement_authority(self):
        self.closing()
        original = self.files()
        with self.assertRaises(ValueError):
            self.retire(dict(self.event, claim_before=None))
        journal = records.load(records.journal_path(self.state, self.event['id']))
        journal.pop('drain')
        records.save(records.journal_path(self.state, self.event['id']), journal)
        with self.assertRaisesRegex(ValueError, 'publisher-drain-required'):
            self.retire()
        self.assertEqual(self.files(), original)

    def test_symlink_member_and_directory_do_not_grant_retirement(self):
        target = self.root / 'foreign-purpose'
        target.write_text('repair\n')
        (self.directory / 'purpose').unlink()
        (self.directory / 'purpose').symlink_to(target)
        with records.locked(self.state):
            drain = publishers.drain(self.state, self.task, 7)
            with self.assertRaises(ValueError):
                claims.capture(self.state, self.task, drain, 7)
        self.assertTrue((self.directory / 'purpose').is_symlink())
        self.directory.rename(self.state / 'retained-symlink-member-claim')
        self.directory.symlink_to(self.state / 'retained-symlink-member-claim', target_is_directory=True)
        with self.assertRaises(ValueError):
            self.closing()
        self.assertTrue(self.directory.is_symlink())

    def test_independent_maintenance_purpose_or_wrong_repair_protocol_is_held(self):
        originals = self.files()
        for member, raw in (('purpose', b'adopt-accounting\n'),
                            ('repair-protocol.json', b'{"protocol":"foreign"}')):
            with self.subTest(member=member):
                (self.directory / member).write_bytes(raw)
                current = self.files()
                with records.locked(self.state):
                    drain = publishers.drain(self.state, self.task, 7)
                    with self.assertRaisesRegex(ValueError, 'capability-binding-conflict'):
                        claims.capture(self.state, self.task, drain, 7)
                self.assertEqual(self.files(), current)
                (self.directory / member).write_bytes(originals[member])

    def test_replay_requires_exact_retained_claim_capability_receipt(self):
        self.closing()
        journal = records.load(records.journal_path(self.state, self.event['id']))
        journal['drain']['receipts'] = []
        records.save(records.journal_path(self.state, self.event['id']), journal)
        original = self.files()
        with self.assertRaisesRegex(ValueError, 'exact-capability-drain-required'):
            self.retire()
        self.assertEqual(self.files(), original)
        self.assertFalse(self.intent().exists())

    def test_self_consistent_snapshot_cannot_substitute_another_task_generation(self):
        self.closing()
        before = self.event['claim_before']
        marker = json.loads(bytes.fromhex(before['files']['task-protocol.json']['hex']))
        marker['task']['generation'] = 'f' * 32
        raw = json.dumps(marker).encode()
        before['files']['task-protocol.json'] = dict(hex=raw.hex(), sha256=hashlib.sha256(raw).hexdigest())
        before['capability_sha256'] = digest(marker)
        # Trusted storage refusal fixture: hashes are internally consistent but
        # cannot replace the actual immutable terminal Task/claim binding.
        records.save(records.event_path(self.state, self.event['id']), self.event)
        original = self.files()
        with self.assertRaisesRegex(ValueError, 'capability-binding-conflict'):
            self.retire()
        self.assertEqual(self.files(), original)
        self.assertFalse(self.intent().exists())

    def test_authenticated_absence_needs_no_new_receipt_for_released_holder(self):
        self.closing()
        shutil.rmtree(self.directory)  # exact holder may release after prepare
        journal = records.load(records.journal_path(self.state, self.event['id']))
        journal['drain']['receipts'] = []  # actual fresh census has no claim now
        records.save(records.journal_path(self.state, self.event['id']), journal)
        self.assertEqual(self.retire()['status'], 'absent')
        self.assertFalse(self.directory.exists())
        self.assertEqual(json.loads(self.intent().read_bytes())['phase'], 'done')


if __name__ == '__main__':
    unittest.main()
