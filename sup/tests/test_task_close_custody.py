"""Legacy task custody sweeps preserve terminal-close work at every boundary."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from plan_locks import Locks
from task_close import close, records, source_profiles
import task_custody


class TaskCloseCustodyTests(unittest.TestCase):
    def test_terminal_intent_written_during_census_keeps_task_custody(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            leases = state / 'task-leases'
            leases.mkdir()
            path = leases / 'A6-21.json'
            row = {
                'task_code': 'A6-21', 'generation': 'a' * 32, 'phase': 'bound',
                'host': 'sknana', 'identity': {'pid': 123, 'boot': 'boot', 'created': 4},
                'pr': 17, 'branch': 'pilot/task', 'packet': '# TASK\n',
            }
            records.save(path, row)
            projection = leases / 'A6-21.md'
            projection.write_text(row['packet'])
            before = path.read_bytes()
            barrier = state / '.task-close' / 'by-task' / ('A6-21-' + row['generation'] + '.json')

            def write_intent(_row):
                records.save(barrier, {'event_id': 'b' * 64, 'identity': {'pr': 17}})
                return 'closed'

            with mock.patch.object(task_custody, 'dead', return_value=True), \
                    mock.patch.object(task_custody, 'terminal_pr', side_effect=write_intent):
                self.assertFalse(task_custody.reconcile(state, 'A6-21', lambda _: False))

            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(projection.read_text(), row['packet'])
            self.assertTrue(barrier.is_file())

    def test_terminal_event_without_intent_file_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            leases = state / 'task-leases'
            leases.mkdir()
            path = leases / 'A6-21.json'
            row = {
                'task_code': 'A6-21', 'generation': 'a' * 32, 'phase': 'terminal',
                'terminal_event': 'b' * 64, 'host': 'sknana',
                'identity': {'pid': 123, 'boot': 'boot', 'created': 4}, 'pr': 17,
            }
            path.write_text(json.dumps(row))
            before = path.read_bytes()
            terminal_lookup = mock.Mock(return_value=None)
            census = mock.Mock(return_value=False)
            with mock.patch.object(task_custody, 'dead', return_value=True), \
                    mock.patch.object(task_custody, 'terminal_pr', terminal_lookup), \
                    mock.patch.object(task_custody, 'observed_effects', census):
                task_custody.reconcile_all(state)
            terminal_lookup.assert_not_called()
            census.assert_not_called()
            self.assertEqual(path.read_bytes(), before)

    def test_legacy_sweep_at_each_close_boundary_preserves_and_converges_once(self):
        boundaries = ('intent', 'task', 'projection', 'locks', 'completion')
        for boundary in boundaries:
            with self.subTest(boundary=boundary), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                state = root / 'state'
                state.mkdir()
                tasks = root / 'tasks'
                code = 'A6-21'
                generation = 'a' * 32
                number = 17
                packet = '# TASK\nTASK_CODE: A6-21\n'
                profile_body = {
                    'schema': 'task-source-profile/v2', 'files': {}, 'modes': {}, 'types': {}}
                digest = hashlib.sha256(json.dumps(
                    profile_body, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
                profile_ref = source_profiles.retain(state, dict(profile_body, digest=digest))
                lease = {
                    'task_code': code, 'generation': generation, 'packet': packet,
                    'identity': {'pid': 123, 'boot': 'boot', 'created': 4}, 'host': 'sknana',
                    'phase': 'bound', 'branch': 'pilot/task', 'pr': number,
                    'source_profile_ref': profile_ref,
                }
                task_path = state / 'task-leases' / (code + '.json')
                records.save(task_path, lease)
                projection = state / 'task-leases' / (code + '.md')
                projection.write_text(packet)
                pr = {
                    'number': number, 'state': 'closed', 'merged': True,
                    'head': {'sha': 'b' * 40, 'ref': 'pilot/task',
                             'repo': {'full_name': records.REPO}},
                    'base': {'ref': 'main', 'repo': {'full_name': records.REPO}},
                }
                observed = {'pr': pr, 'main': 'c' * 40, 'terminal': 'merged',
                            'merge_sha': 'd' * 40, 'provider_sha256': 'e' * 64}
                identity_value = {
                    'repo': records.REPO, 'task_code': code, 'generation': generation,
                    'packet_sha256': records.packet(lease), 'pr': number, 'branch': 'pilot/task',
                    'head': 'b' * 40, 'base_repo': records.REPO, 'base_ref': 'main',
                    'terminal': 'merged', 'merge_sha': 'd' * 40,
                }
                admission = {'kind': 'retained-task-creation-v1', 'pr': number}
                env = mock.patch.dict(os.environ, {'PILOT_EVIDENCE_TASKS': str(tasks)})
                env.start()
                self.addCleanup(env.stop)
                if boundary == 'locks':
                    locks = Locks(tasks / 'locks', int(time.time()) - 1, [],
                                  lambda _: 'OPEN', lambda _: True)
                    locks.acquire(code, ['shared/file.py'])
                    locks.bind(code, number)

                original_save = records.save
                original_unlink = Path.unlink
                original_release = close._release_locks
                stopped = {'value': False}

                def saved(path, row):
                    original_save(path, row)
                    path = Path(path)
                    hit = ((boundary == 'intent' and path.name.endswith('.json') and
                            path.parent.name == 'by-task') or
                           (boundary == 'task' and path == task_path and
                            row.get('phase') == 'terminal') or
                           (boundary == 'completion' and path.parent.name == 'completions'))
                    if hit and not stopped['value']:
                        stopped['value'] = True
                        raise RuntimeError('simulated close crash at ' + boundary)

                def unlinked(path, *args, **kwargs):
                    result = original_unlink(path, *args, **kwargs)
                    if (boundary == 'projection' and path == projection and
                            not stopped['value']):
                        stopped['value'] = True
                        raise RuntimeError('simulated close crash at ' + boundary)
                    return result

                def released(*args, **kwargs):
                    result = original_release(*args, **kwargs)
                    if boundary == 'locks' and not stopped['value']:
                        stopped['value'] = True
                        raise RuntimeError('simulated close crash at ' + boundary)
                    return result

                wake_keys = set()

                def wake(key):
                    wake_keys.add(key)

                with mock.patch.object(close.identity, 'observe', return_value=observed), \
                        mock.patch.object(close.identity, 'binding', return_value=admission), \
                        mock.patch.object(close.identity, 'identify', return_value=identity_value), \
                        mock.patch.object(records, 'save', side_effect=saved), \
                        mock.patch.object(Path, 'unlink', unlinked), \
                        mock.patch.object(close, '_release_locks', side_effect=released):
                    with self.assertRaisesRegex(RuntimeError, 'simulated close crash'):
                        close.reconcile(state, '/unused', number, wake=wake)

                before_sweep = task_path.read_bytes()
                with mock.patch.object(task_custody, 'dead', return_value=True), \
                        mock.patch.object(task_custody, 'terminal_pr', return_value=None), \
                        mock.patch.object(task_custody, 'observed_effects', return_value=False):
                    task_custody.reconcile_all(state)
                self.assertEqual(task_path.read_bytes(), before_sweep)

                with mock.patch.object(close.identity, 'observe', return_value=observed), \
                        mock.patch.object(close.identity, 'binding', return_value=admission), \
                        mock.patch.object(close.identity, 'identify', return_value=identity_value):
                    outcome = close.reconcile(state, '/unused', number, wake=wake)
                    replay = close.reconcile(state, '/unused', number, wake=wake)

                terminal = records.task(state, code)
                self.assertEqual(terminal['phase'], 'terminal')
                self.assertTrue(terminal['terminal_event'])
                self.assertEqual(terminal['terminal_event'], outcome['event_id'])
                self.assertEqual(replay, outcome)
                self.assertEqual(wake_keys, {outcome['event_id']})
                self.assertFalse(projection.exists())
                completion = state / '.task-close' / 'completions' / (outcome['event_id'] + '.json')
                self.assertEqual(json.loads(completion.read_text())['event_id'], outcome['event_id'])
                if boundary == 'locks':
                    self.assertEqual(locks.records(), [])


if __name__ == '__main__':
    unittest.main()
