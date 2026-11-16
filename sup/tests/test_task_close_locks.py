"""Exact lock generations and publisher-safe terminal retirement.

These qualification tests use central files in an isolated temporary directory.
No provider, application, service or process-liveness authority is mocked in.
"""
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from plan_locks import Locks, Refused
from repair_lifecycle.records import digest
from task_close.locks import retire_exact


class TerminalLocks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / 'state'
        self.state.mkdir()
        self.directory = self.root / 'locks'
        self.packet = 'TASK_CODE: S\nEXACT: packet\n'
        self.generation = 'a' * 32
        self.packet_sha = hashlib.sha256(self.packet.encode()).hexdigest()
        self.lease = dict(task_code='S', generation=self.generation, packet=self.packet,
                          phase='bound', pr=22, branch='codex/s')
        self.put('task-leases/S.json', self.lease)
        self.locks = self.make()
        self.locks.acquire('S', ['A', 'B'])
        self.snapshot = [row for _, row in self.locks.records()]
        self.lease['lock_rows'] = copy.deepcopy(self.snapshot)
        self.put('task-leases/S.json', self.lease)

    def put(self, name, value):
        path = self.state / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    def make(self, status='OPEN'):
        return Locks(self.directory, 100000, [], lambda _: status, lambda _: True, state=self.state)

    def bind(self, **changes):
        args = dict(state=self.state, task_generation=self.generation,
                    packet_sha256=self.packet_sha, expected_rows=self.snapshot)
        args.update(changes)
        self.locks.bind('S', 22, **args)
        return [row for _, row in self.locks.records()]

    def closing(self, kind='merged'):
        before = copy.deepcopy(self.lease)
        identity = dict(repo='Khalid9814/baloot-platform', task_code='S',
                        generation=self.generation, packet_sha256=self.packet_sha,
                        pr=22, branch='codex/s', head='b' * 40,
                        base_repo='Khalid9814/baloot-platform', base_ref='main',
                        terminal=kind, merge_sha='c' * 40 if kind == 'merged' else None)
        event_id = digest(identity)
        self.event = dict(schema='task-terminal-event/v1', id=event_id,
                          identity=identity, task_before=before)
        self.journal = dict(schema='task-terminal-close/v1', event_id=event_id, phase='closing',
                            drain=dict(schema='task-publisher-drain/v1', task_code='S',
                                       generation=self.generation, packet_sha256=self.packet_sha,
                                       registry_sha256=digest([]), receipts=[]))
        self.put('.task-close/events/' + event_id + '.json', self.event)
        self.put('.task-close/journals/' + event_id + '.json', self.journal)
        self.lease.update(phase='closing', terminal_event=event_id)
        self.put('task-leases/S.json', self.lease)
        return self.event

    def retire(self, rows):
        return retire_exact(self.directory, self.event, rows, state=self.state)

    def test_generation_is_not_name_or_clock_and_stale_bind_preserves_replacement(self):
        old = self.snapshot
        for path, _ in self.locks.records():
            path.unlink()
        self.locks.acquire('S', ['A', 'B'])
        newer = [row for _, row in self.locks.records()]
        for first, second in zip(old, newer):
            self.assertEqual(first['acquired'], second['acquired'])
            self.assertNotEqual(first['lock_generation'], second['lock_generation'])
        with self.assertRaisesRegex(Refused, 'CAS-conflict'):
            self.bind()
        self.assertEqual([row for _, row in self.locks.records()], newer)

    def test_bind_current_central_generation_packet_pr_and_exact_snapshot(self):
        rows = self.bind()
        self.assertEqual({r['task_generation'] for r in rows}, {self.generation})
        self.assertEqual({r['packet_sha256'] for r in rows}, {self.packet_sha})
        self.assertEqual({r['pr'] for r in rows}, {22})
        self.assertEqual({r['lock_generation'] for r in rows},
                         {r['lock_generation'] for r in self.snapshot})
        self.bind()  # replay of the same original captured reservation is idempotent
        for change in (dict(task_generation='f' * 32), dict(packet_sha256='f' * 64)):
            with self.assertRaises(ValueError):
                self.bind(**change)
        self.lease['pr'] = 23
        self.put('task-leases/S.json', self.lease)
        with self.assertRaises(ValueError):
            self.bind()
        self.assertEqual([row for _, row in self.locks.records()], rows)

    def test_same_task_name_cannot_substitute_a_new_captured_generation(self):
        replacements = [dict(row, lock_generation='f' * 32) for row in self.snapshot]
        for row in replacements:
            self.locks._save(self.locks.path(row['path']), row)
        with self.assertRaisesRegex(ValueError, 'central-snapshot-conflict'):
            self.bind(expected_rows=replacements)
        self.assertEqual([row for _, row in self.locks.records()], replacements)

    def test_closing_generation_rejects_acquire_and_bind(self):
        self.closing()
        with self.assertRaisesRegex(ValueError, 'terminal-generation'):
            self.locks.acquire('S', ['NEW'])
        with self.assertRaisesRegex(ValueError, 'terminal-or-inactive'):
            self.bind()
        self.assertEqual([row for _, row in self.locks.records()], self.snapshot)

    def test_independent_recover_never_releases_closed_or_merged(self):
        bound = self.bind()
        for status in ('CLOSED', 'MERGED'):
            contender = self.make(status)
            self.assertEqual(contender.recover(), bound)
            self.assertEqual({d['kind'] for d in contender.diagnostics}, {'lock-terminal-close-required'})
        self.assertEqual([row for _, row in self.locks.records()], bound)

    def test_title_only_pr_match_never_binds_unbound_lock(self):
        self.locks.open = [dict(number=22, title='fix (S)', files=['A', 'B'])]
        self.locks.recover()
        self.assertEqual([row for _, row in self.locks.records()], self.snapshot)

    def test_exact_terminal_retirement_is_replayable_and_closed_is_distinct(self):
        bound = self.bind()
        event = self.closing(kind='closed')
        result = self.retire(bound)
        self.assertEqual(set(result['retired']), {'A', 'B'})
        self.assertEqual(self.locks.records(), [])
        self.assertEqual(set(self.retire(bound)['absent']), {'A', 'B'})
        self.assertEqual(event['identity']['terminal'], 'closed')
        self.assertIsNone(event['identity']['merge_sha'])
        self.assertFalse((self.directory / '.pending').exists())

    def test_old_event_preserves_same_slice_time_new_generation_lock(self):
        bound = self.bind()
        self.closing()
        replacement = dict(bound[0], lock_generation='f' * 32)
        self.locks._save(self.locks.path(replacement['path']), replacement)
        result = self.retire(bound)
        self.assertEqual(result['replaced'], [replacement['path']])
        self.assertEqual([r for _, r in self.locks.records()], [replacement])

    def test_new_task_generation_blocks_old_terminal_proof(self):
        bound = self.bind()
        self.closing()
        newer = dict(self.lease, generation='f' * 32, phase='bound', terminal_event=None)
        self.put('task-leases/S.json', newer)
        with self.assertRaisesRegex(ValueError, 'task-conflict'):
            self.retire(bound)
        self.assertEqual([row for _, row in self.locks.records()], bound)

    def test_missing_drain_or_unpublished_event_never_retires(self):
        bound = self.bind()
        self.closing()
        journal_path = '.task-close/journals/' + self.event['id'] + '.json'
        bad = dict(self.journal)
        bad.pop('drain')
        self.put(journal_path, bad)
        with self.assertRaisesRegex(ValueError, 'publisher-drain-required'):
            self.retire(bound)
        self.put(journal_path, self.journal)
        caller_event = dict(self.event, extra='caller authority')
        with self.assertRaisesRegex(ValueError, 'event-conflict'):
            retire_exact(self.directory, caller_event, bound, state=self.state)
        self.assertEqual([row for _, row in self.locks.records()], bound)

    def test_legacy_four_field_rows_are_retained_with_typed_diagnostic(self):
        bound = self.bind()
        self.closing()
        legacy = {k: bound[0][k] for k in ('path', 'slice_id', 'acquired', 'pr')}
        self.locks._save(self.locks.path(legacy['path']), legacy)
        result = self.retire([legacy])
        self.assertEqual(result['held'][0]['reason'], 'lock-generation-binding-reconciliation-required')
        contender = self.make('MERGED')
        contender.recover()
        self.assertTrue(any(d['kind'] == 'lock-reconciliation-required' for d in contender.diagnostics))
        self.assertEqual(self.locks._read(self.locks.path(legacy['path'])), legacy)

    def interrupt_retirement(self, rows):
        original = Path.unlink
        second = self.locks.path(rows[1]['path'])
        def interrupted(path, *args, **kwargs):
            if path == second:
                raise OSError('simulated crash after first lock deletion')
            return original(path, *args, **kwargs)
        with patch.object(Path, 'unlink', interrupted):
            with self.assertRaises(OSError):
                self.retire(rows)
        pending = json.loads((self.directory / '.pending').read_text())
        self.assertEqual(pending['version'], 3)
        self.assertIsNone(pending['changes'][0]['after'])
        self.assertEqual(pending['changes'][0]['lock_generation'], rows[0]['lock_generation'])
        return pending

    def test_versioned_delete_replays_exact_before_and_expected_absence(self):
        rows = self.bind()
        self.closing()
        self.interrupt_retirement(rows)
        self.assertFalse(self.locks.path(rows[0]['path']).exists())
        self.assertTrue(self.locks.path(rows[1]['path']).exists())
        self.assertEqual(self.make().records(), [])
        self.assertFalse((self.directory / '.pending').exists())

    def test_replay_conflict_preserves_replacement_and_retains_pending(self):
        rows = self.bind()
        self.closing()
        self.interrupt_retirement(rows)
        second = self.locks.path(rows[1]['path'])
        replacement = dict(rows[1], lock_generation='f' * 32, slice_id='FOREIGN')
        second.write_text(json.dumps(replacement))
        with self.assertRaisesRegex(Refused, 'replacement preserved'):
            self.make().records()
        self.assertEqual(json.loads(second.read_text()), replacement)
        self.assertTrue((self.directory / '.pending').exists())
        self.assertFalse(self.locks.path(rows[0]['path']).exists())

    def test_replay_revalidates_current_task_and_immutable_event(self):
        rows = self.bind()
        self.closing()
        self.interrupt_retirement(rows)
        self.put('task-leases/S.json', dict(self.lease, generation='e' * 32))
        with self.assertRaisesRegex(ValueError, 'task-conflict'):
            self.make().records()
        self.assertTrue(self.locks.path(rows[1]['path']).exists())
        self.put('task-leases/S.json', self.lease)
        self.put('.task-close/events/' + self.event['id'] + '.json', dict(self.event, modified=True))
        with self.assertRaisesRegex(Refused, 'event changed'):
            self.make().records()
        self.assertTrue(self.locks.path(rows[1]['path']).exists())

    def test_exact_admitted_unbound_uuid_retires_after_actual_create_before_bind(self):
        self.closing()
        expected=[dict(v,pr=22,task_generation=self.generation,packet_sha256=self.packet_sha) for v in self.snapshot]
        result=self.retire(expected)
        self.assertEqual(set(result['retired']),{'A','B'})
        self.assertEqual(result['replaced'],[])
        self.assertEqual(result['held'],[])
        self.assertEqual(self.locks.records(),[])
        self.assertEqual(set(self.retire(expected)['absent']),{'A','B'})

    def test_mixed_original_and_bound_images_of_the_same_admitted_uuid_retire(self):
        bound=self.bind()
        self.locks._save(self.locks.path(self.snapshot[0]['path']),self.snapshot[0])
        self.closing();result=self.retire(bound)
        self.assertEqual(set(result['retired']),{'A','B'})
        self.assertEqual(result['replaced'],[])
        self.assertEqual(self.locks.records(),[])

    def test_new_unbound_uuid_with_same_task_name_is_preserved(self):
        before=self.snapshot[0];foreign=dict(before,lock_generation='f'*32)
        self.locks._save(self.locks.path(before['path']),foreign)
        self.closing()
        expected=[dict(v,pr=22,task_generation=self.generation,packet_sha256=self.packet_sha) for v in self.snapshot]
        result=self.retire(expected)
        self.assertIn(before['path'],result['replaced'])
        self.assertEqual(self.locks._read(self.locks.path(before['path'])),foreign)
        self.assertEqual(len(result['retired']),1)

    def test_symlink_authority_does_not_grant_retirement(self):
        rows = self.bind()
        self.closing()
        event_path = self.state / '.task-close/events' / (self.event['id'] + '.json')
        target = self.root / 'foreign-event.json'
        target.write_bytes(event_path.read_bytes())
        event_path.unlink()
        event_path.symlink_to(target)
        with self.assertRaises(ValueError):
            self.retire(rows)
        self.assertEqual([row for _, row in self.locks.records()], rows)

    def test_pending_v1_and_v2_reservation_semantics_remain(self):
        # Historical pending formats retain their rollback contract; migration
        # does not attribute their four-field records to a task generation.
        for path, _ in self.locks.records():
            path.unlink()
        old = {k: self.snapshot[0][k] for k in ('path', 'slice_id', 'acquired', 'pr')}
        for journal in (dict(version=1, changes=[dict(before=None, after=old)]),
                        dict(version=2, phase='prepared', changes=[dict(before=None, after=old)])):
            self.locks.path(old['path']).write_text(json.dumps(old))
            (self.directory / '.pending').write_text(json.dumps(journal))
            self.assertEqual(self.make().records(), [])


if __name__ == '__main__':
    unittest.main()
