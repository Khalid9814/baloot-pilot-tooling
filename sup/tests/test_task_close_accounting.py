"""Hosted accounting/typed-slot crash and ownership tests; no live destinations.

C03-C07/P03 use the actual ledger and projection writers. External terminal
identity qualification is tested by the engine suite; events here are canonical
central fixtures, never provider or Completion authority.
"""
import copy
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from task_close import accounting as a


class Accounting(unittest.TestCase):
    def setUp(self):
        live = patch.dict(os.environ, BALOOT2_SHADOW='0'); live.start(); self.addCleanup(live.stop)
        temporary = tempfile.TemporaryDirectory(); self.addCleanup(temporary.cleanup)
        self.state = Path(temporary.name)
        (self.state/'task-leases').mkdir()
        self.task = dict(task_code='S1', generation='1'*32, packet='TASK_CODE: S1\n',
                         branch='codex/s1', pr=7, phase='bound', run='/fixture/run')
        self.write_task()
        self.head = 'a'*40; self.merge = 'b'*40

    def write_task(self):
        (self.state/'task-leases/S1.json').write_text(json.dumps(self.task))

    def slot(self, *, eligible=True):
        generation = a.admit(self.state, 7, self.task['run'], a.REPO,
                             self.task['branch'], self.head)['generation']
        a.marker(self.state, 7, generation, 'fix', '2')
        a.marker(self.state, 7, generation, 'reviewed', self.head)
        if eligible: a.merge_intent(self.state, 7, generation, self.head, a.REPO)
        return generation

    def event(self, *, terminal='merged', **changes):
        identity = dict(repo=a.REPO, task_code=self.task['task_code'],
                        generation=self.task['generation'],
                        packet_sha256=hashlib.sha256(self.task['packet'].encode()).hexdigest(),
                        pr=7, branch=self.task['branch'], head=self.head,
                        base_repo=a.REPO, base_ref='main', terminal=terminal,
                        merge_sha=self.merge if terminal == 'merged' else None)
        identity.update(changes)
        event = dict(schema='task-terminal-event/v1', id=a.digest(identity), identity=identity)
        a.store(self.state, '.task-close/events/'+event['id']+'.json', event)
        return event

    def test_baseline_and_unique_physical_merge_survive_replay(self):
        (self.state/'merged').write_text('41\n')
        self.slot(); event = self.event()
        self.assertEqual(a.retire(self.state, event)['status'], 'ok')
        first = a.commit(self.state, event); second = a.commit(self.state, event)
        self.assertEqual((first['count'], second['count']), (42, 42))
        self.assertTrue(first['accounted']); self.assertFalse(second['accounted'])
        self.assertEqual(first['physical_id'], second['physical_id'])
        self.assertEqual((self.state/'merged').read_text(), '42\n')
        ledger = json.loads((self.state/'.task-close/accounting.json').read_text())
        self.assertEqual(ledger['baseline'], 41)
        self.assertEqual(len(ledger['merges']), 1)
        self.assertTrue((self.state/'.task-close/events'/f"{event['id']}.json").exists())
        self.assertFalse(any((self.state/n).exists() for n in a.MARKERS))

    def test_concurrent_observers_record_one_physical_charge(self):
        self.slot(); event = self.event(); a.retire(self.state, event)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: a.commit(self.state, event), range(2)))
        self.assertEqual([x['count'] for x in results], [1, 1])
        self.assertEqual(sum(x['accounted'] for x in results), 1)

    def test_commit_after_ledger_before_scalar_replays_without_double_count(self):
        self.slot(); event = self.event(); a.retire(self.state, event)
        store = a.store
        def crash(state, name, value, **kwargs):
            if name == 'merged': raise OSError('crash after ledger fsync')
            return store(state, name, value, **kwargs)
        with patch.object(a, 'store', side_effect=crash), self.assertRaises(OSError):
            a.commit(self.state, event)
        output = a.commit(self.state, event)
        self.assertEqual(output['count'], 1); self.assertFalse(output['accounted'])
        self.assertEqual(a.count(self.state)['count'], 1)

    def test_before_ledger_commit_crash_retries_once(self):
        self.slot(); event = self.event(); a.retire(self.state, event)
        store = a.store
        def crash(state, name, value, **kwargs):
            if name == '.task-close/accounting.json': raise OSError('before ledger')
            return store(state, name, value, **kwargs)
        with patch.object(a, 'store', side_effect=crash), self.assertRaises(OSError):
            a.commit(self.state, event)
        self.assertTrue(a.commit(self.state, event)['accounted'])
        self.assertEqual(a.commit(self.state, event)['count'], 1)

    def test_retrospective_terminal_sweep_has_no_goal_eligibility(self):
        (self.state/'merged').write_text('9\n')
        for head, merge in (('a'*40, 'b'*40), ('c'*40, 'd'*40)):
            event = self.event(head=head, merge_sha=merge)
            self.assertEqual(a.retire(self.state, event)['status'], 'ok')
            output = a.commit(self.state, event)
            self.assertFalse(output['accounted']); self.assertEqual(output['count'], 9)

    def test_slot_admission_without_before_put_intent_is_not_eligible(self):
        self.slot(eligible=False); event = self.event()
        a.retire(self.state, event)
        output = a.commit(self.state, event)
        self.assertEqual(output['count'], 0); self.assertFalse(output['accounted'])

    def test_legacy_current_and_scalar_do_not_guess_plus_one_or_zero(self):
        (self.state/'merged').write_text('9\n')
        (self.state/'current').write_text('7 /legacy/run\n')
        event = self.event()
        self.assertEqual(a.retire(self.state, event)['status'], 'slot-reconciliation-required')
        output = a.commit(self.state, event)
        self.assertEqual(output['status'], 'accounting-reconciliation-required')
        self.assertIsNone(output['count']); self.assertFalse(output['accounted'])
        self.assertEqual((self.state/'current').read_text(), '7 /legacy/run\n')
        self.assertEqual((self.state/'merged').read_text(), '9\n')
        self.assertFalse((self.state/'.task-close/accounting.json').exists())

    def test_closed_unmerged_retires_exact_owned_markers_without_charge(self):
        self.slot(eligible=False); event = self.event(terminal='closed')
        self.assertEqual(a.retire(self.state, event)['status'], 'ok')
        output = a.commit(self.state, event)
        self.assertEqual((output['terminal'], output['count']), ('closed', 0))
        self.assertFalse(output['accounted'])
        self.assertFalse(any((self.state/n).exists() for n in a.MARKERS))

    def test_new_slot_generation_is_preserved_by_old_event_and_token(self):
        generation = self.slot(); event = self.event()
        a.retire(self.state, event); a.commit(self.state, event)
        self.task.update(generation='2'*32, pr=8, branch='codex/s2')
        self.write_task()
        newer = a.admit(self.state, 8, '/new/run', a.REPO, 'codex/s2', 'c'*40)['generation']
        a.marker(self.state, 8, newer, 'fix', '1')
        before = {n: a.encoded(self.state, n) for n in a.MARKERS}
        self.assertEqual(a.retire(self.state, event)['status'], 'ok')
        with self.assertRaisesRegex(ValueError, 'newer slot'):
            a.marker(self.state, 7, generation, 'reviewed', self.head)
        self.assertEqual(before, {n: a.encoded(self.state, n) for n in a.MARKERS})
        self.assertEqual(a.commit(self.state, event)['count'], 1)

    def test_changed_projection_is_not_deleted(self):
        self.slot(); event = self.event()
        (self.state/'fix').write_text('foreign-owner\n')
        with self.assertRaisesRegex(ValueError, 'marker changed'):
            a.retire(self.state, event)
        self.assertEqual((self.state/'fix').read_text(), 'foreign-owner\n')
        self.assertTrue((self.state/'current').exists())

    def test_raw_current_replacement_preserves_all_auxiliary_markers(self):
        self.slot(); event = self.event()
        (self.state/'current').write_text('8 /foreign/run\n')
        before = {n: a.encoded(self.state, n) for n in a.MARKERS}
        with self.assertRaisesRegex(ValueError, 'marker changed'):
            a.retire(self.state, event)
        self.assertEqual(before, {n: a.encoded(self.state, n) for n in a.MARKERS})

    def test_admission_crash_with_pending_current_is_recovered_locally(self):
        store = a.store
        def crash(state, name, value, **kwargs):
            if name == 'current': raise OSError('after slot intent before projection')
            return store(state, name, value, **kwargs)
        with patch.object(a, 'store', side_effect=crash), self.assertRaises(OSError):
            a.admit(self.state, 7, '/fixture/run', a.REPO, 'codex/s1', self.head)
        self.assertFalse((self.state/'current').exists())
        self.assertEqual(a.count(self.state)['count'], 0)
        self.assertEqual((self.state/'current').read_text(), '7 /fixture/run\n')

    def test_retirement_crash_after_unlink_replays_only_pending_owned_absence(self):
        generation = self.slot(); event = self.event(); store = a.store
        def crash(state, name, value, **kwargs):
            if (name.endswith(generation+'.json') and value.get('phase') == 'retiring' and
                    value.get('pending') is None and value['markers']['fix'] is None):
                raise OSError('after owned unlink')
            return store(state, name, value, **kwargs)
        with patch.object(a, 'store', side_effect=crash), self.assertRaises(OSError):
            a.retire(self.state, event)
        self.assertFalse((self.state/'fix').exists())
        self.assertEqual(a.retire(self.state, event)['status'], 'ok')
        self.assertFalse(any((self.state/n).exists() for n in a.MARKERS))

    def test_same_physical_merge_with_changed_task_is_conflict_not_second_charge(self):
        self.slot(); event = self.event(); a.retire(self.state, event); a.commit(self.state, event)
        self.task['generation'] = '2'*32; self.write_task()
        generation = self.slot(eligible=False); changed = self.event()
        with self.assertRaisesRegex(ValueError, 'merge intent conflict'):
            a.merge_intent(self.state, 7, generation, self.head, a.REPO)
        self.assertEqual(a.retire(self.state, changed)['status'], 'slot-conflict')
        output = a.commit(self.state, changed)
        self.assertEqual(output['status'], 'accounting-identity-conflict')
        self.assertFalse(output['accounted']); self.assertEqual(a.count(self.state)['count'], 1)

    def test_conflicting_merge_sha_cannot_charge_same_pr_again(self):
        self.slot(); event = self.event(); a.retire(self.state, event); a.commit(self.state, event)
        changed = self.event(merge_sha='c'*40)
        output = a.commit(self.state, changed)
        self.assertEqual(output['status'], 'accounting-identity-conflict')
        self.assertEqual(a.count(self.state)['count'], 1)

    def test_event_with_wrong_task_binding_is_not_eligible_or_retired(self):
        self.slot(); event = self.event(packet_sha256='e'*64)
        current = (self.state/'current').read_bytes()
        self.assertEqual(a.retire(self.state, event)['status'], 'slot-conflict')
        self.assertEqual(a.commit(self.state, event)['status'], 'accounting-identity-conflict')
        self.assertEqual((self.state/'current').read_bytes(), current)

    def test_event_not_matching_canonical_record_is_refused(self):
        self.slot(); event = self.event(); forged = copy.deepcopy(event)
        forged['identity']['head'] = 'c'*40
        with self.assertRaises(ValueError): a.commit(self.state, forged)
        forged = copy.deepcopy(event); forged['unretained'] = 'provider data'
        with self.assertRaises(ValueError): a.retire(self.state, forged)

    def test_invalid_scalar_and_symlinked_authority_are_not_absence(self):
        (self.state/'merged').write_text('not-a-count\n')
        with self.assertRaisesRegex(ValueError, 'invalid merged scalar'): a.count(self.state)
        (self.state/'merged').unlink()
        outside = self.state/'outside'; outside.mkdir()
        (self.state/'.task-close').symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'symlink'): a.count(self.state)

    def test_merge_put_needs_current_reviewed_head_and_task_generation(self):
        generation = self.slot(eligible=False)
        with self.assertRaisesRegex(ValueError, 'PUT head'):
            a.merge_intent(self.state, 7, generation, 'c'*40, a.REPO)
        self.task['generation'] = '2'*32; self.write_task()
        with self.assertRaisesRegex(ValueError, 'generation changed'):
            a.merge_intent(self.state, 7, generation, self.head, a.REPO)
        self.assertFalse(list((self.state/'.task-close/merge-intents').glob('*.json')))

    def test_closing_generation_cannot_mutate_or_nonterminal_retire_slot(self):
        generation = self.slot(eligible=False)
        self.task['phase'] = 'closing'; self.write_task()
        before = {n: a.encoded(self.state, n) for n in a.MARKERS}
        with self.assertRaises(ValueError): a.marker(self.state, 7, generation, 'fix', '3')
        with self.assertRaises(ValueError): a.retire_slot(self.state, 7, generation)
        self.assertEqual(before, {n: a.encoded(self.state, n) for n in a.MARKERS})

    def test_shadow_and_default_reserve_no_future_eligibility(self):
        for value in ('1', None):
            with self.subTest(value=value):
                environment = dict(os.environ)
                if value is None: environment.pop('BALOOT2_SHADOW', None)
                else: environment['BALOOT2_SHADOW'] = value
                with patch.dict(os.environ, environment, clear=True), self.assertRaisesRegex(ValueError, 'shadow-mode'):
                    a.admit(self.state, 7, '/fixture/run', a.REPO, 'codex/s1', self.head)
                self.assertFalse((self.state/'.task-close').exists())
                self.assertFalse((self.state/'current').exists())

    def test_manual_stop_is_preserved_by_all_accounting_operations(self):
        (self.state/'STOP').write_text('owner stop\n')
        self.slot(); event = self.event(); a.retire(self.state, event); a.commit(self.state, event)
        self.assertEqual((self.state/'STOP').read_text(), 'owner stop\n')


if __name__ == '__main__': unittest.main()
