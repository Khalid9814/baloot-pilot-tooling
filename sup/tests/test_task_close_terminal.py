"""Terminal Task close identity and durable custody contracts."""
from pathlib import Path
import hashlib
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from task_close import close, go, records, source_profile, source_profiles
from plan_locks import Locks
from task_custody import code as task_code_from_packet
from repair_lifecycle import creation_ready, creation_records, creation_transport


class TaskCloseTerminalTests(unittest.TestCase):
    def setUp(self):
        self._initialize_fixture()

    def _initialize_fixture(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.state = self.root / 'state'
        self.state.mkdir()
        self.tasks = self.root / 'tasks'
        self.code = 'A6-21'
        self.generation = 'a' * 32
        self.number = 17
        self.packet = '# TASK\nTASK_CODE: A6-21\n'
        body = {'schema': 'task-source-profile/v2', 'files': {}, 'modes': {}, 'types': {}}
        digest = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        self.profile = dict(body, digest=digest)
        ref = source_profiles.retain(self.state, self.profile)
        self.lease = {'task_code': self.code, 'generation': self.generation, 'packet': self.packet,
                      'identity': {'pid': 123, 'boot': 'boot', 'created': 4}, 'host': 'sknana',
                      'phase': 'bound', 'branch': 'pilot/task', 'pr': self.number,
                      'source_profile_ref': ref}
        records.save(self.state / 'task-leases' / (self.code + '.json'), self.lease)
        (self.state / 'task-leases' / (self.code + '.md')).write_text(self.packet)
        self.pr = {'number': self.number, 'state': 'closed', 'merged': True,
                   'head': {'sha': 'b' * 40, 'ref': 'pilot/task',
                            'repo': {'full_name': records.REPO}},
                   'base': {'ref': 'main', 'repo': {'full_name': records.REPO}}}
        self.observed = {'pr': self.pr, 'main': 'c' * 40, 'terminal': 'merged',
                         'merge_sha': 'd' * 40, 'provider_sha256': 'e' * 64}
        self.identity_value = {'repo': records.REPO, 'task_code': self.code,
                               'generation': self.generation, 'packet_sha256': records.packet(self.lease),
                               'pr': self.number, 'branch': 'pilot/task', 'head': 'b' * 40,
                               'base_repo': records.REPO, 'base_ref': 'main',
                               'terminal': 'merged', 'merge_sha': 'd' * 40}
        self.admission = {'kind': 'retained-task-creation-v1', 'pr': self.number}
        self.env = mock.patch.dict(os.environ, {'PILOT_EVIDENCE_TASKS': str(self.tasks)})
        self.env.start()
        self.addCleanup(self.env.stop)

    def reconcile(self, wake=None):
        with mock.patch.object(close.identity, 'observe', return_value=self.observed), \
                mock.patch.object(close.identity, 'binding', return_value=self.admission), \
                mock.patch.object(close.identity, 'identify', return_value=self.identity_value):
            return close.reconcile(self.state, '/unused', self.number, wake=wake or (lambda _: None))

    def lock(self, sid, path, pr=None):
        locks = Locks(self.tasks / 'locks', int(time.time()) - 1, [], lambda _: 'OPEN', lambda _: True)
        locks.acquire(sid, [path])
        if pr is not None:
            locks.bind(sid, pr)
        return locks

    def _registered_publication(self):
        session = {'peer': ['192.0.2.1', '1234', '192.0.2.2', '22'],
                   'issuer_key_sha256': 'c' * 64, 'account': 'khalid'}
        claim = {'pr': self.number, 'generation': 'f' * 32}
        claim_root = self.state / ('claimlock-' + str(self.number))
        claim_root.mkdir()
        (claim_root / 'generation').write_text(claim['generation'] + '\n')
        provider = lambda *_: self.profile
        reservation, challenge = go.begin(
            self.state, task_code=self.code, generation=self.generation, kind='writer',
            request_token='d' * 64, publication_id='1' * 32,
            session_provider=lambda: session, profile_provider=provider, claim=claim)
        message = go.accept(
            challenge, task_row=self.lease, claim=claim, profile_provider=provider,
            actual_profile_digest=self.profile['digest'], actor=self.lease['identity'])
        go.issue(self.state, message, session_provider=lambda: session, profile_provider=provider)
        completion = dict(
            schema='worker-task-completion/v1', publication_id=reservation['publication_id'],
            task_code=self.code, generation=self.generation, actor=self.lease['identity'],
            status='complete')
        return reservation, completion, provider

    def test_live_go_publication_blocks_close_until_worker_finishes(self):
        reservation, completion, provider = self._registered_publication()
        barrier = records.member(
            self.state, '.task-close/by-task/' + self.code + '-' + self.generation + '.json')
        with self.assertRaisesRegex(ValueError, '^Task GO publication outstanding; custody retained$'):
            self.reconcile()

        self.assertFalse(barrier.exists())
        self.assertEqual(records.task(self.state, self.code)['phase'], 'bound')
        self.assertEqual(records.load(
            self.state / 'task-publications' / self.generation /
            (reservation['publication_id'] + '.json'))['phase'], 'registered')
        go.finish(self.state, reservation['publication_id'], self.code, self.generation,
                  completion, provider)
        outcome = self.reconcile()
        self.assertEqual(records.task(self.state, self.code)['phase'], 'terminal')
        self.assertEqual(outcome['identity'], self.identity_value)

    def test_completed_go_publication_allows_close(self):
        reservation, completion, provider = self._registered_publication()
        go.finish(self.state, reservation['publication_id'], self.code, self.generation,
                  completion, provider)
        outcome = self.reconcile()
        self.assertEqual(outcome['identity'], self.identity_value)
        self.assertEqual(records.task(self.state, self.code)['phase'], 'terminal')

    def test_minimum_is_exact_current_package_plus_close(self):
        parent = set('''__init__ accounting admission capability claims completion custody engine identity locks
notifications projections publishers records source_profile source_profiles producer_binding
run_custody canonical_run publication_drain publication_abort local_projections
local_projection_receipts worker_projections worker_projection_working worker_transport
worker_transport_recovery'''.split())
        self.assertEqual(set(source_profile._MINIMUM['sup/task_close']), parent)
        self.assertTrue((SUP / 'task_close' / 'close.py').is_file())

    def test_old_retained_source_profile_still_loads(self):
        profile = {
            'schema': 'task-source-profile/v2',
            'files': {
                'sup/task_close/go.py': '1' * 64,
                'sup/task_close/identity.py': '2' * 64,
                'sup/task_close/records.py': '3' * 64,
                'sup/task_close/source_profile.py': '4' * 64,
                'sup/task_close/source_profiles.py': '5' * 64,
            },
            'modes': {name: 292 for name in (
                'sup/task_close/go.py', 'sup/task_close/identity.py',
                'sup/task_close/records.py', 'sup/task_close/source_profile.py',
                'sup/task_close/source_profiles.py')},
            'types': {name: 'file' for name in (
                'sup/task_close/go.py', 'sup/task_close/identity.py',
                'sup/task_close/records.py', 'sup/task_close/source_profile.py',
                'sup/task_close/source_profiles.py')},
            'digest': '9a1490514ac4ea099fa7938d19946936b436b66b10021ad744992fb4055e18c0',
        }
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            target = source_profiles.path(state, profile['digest'])
            target.parent.mkdir(parents=True)
            target.write_text(json.dumps(profile))
            row = {'source_profile_ref': {'schema': source_profiles.SCHEMA,
                                          'digest': profile['digest']}}
            with mock.patch.object(source_profile, 'capture', side_effect=AssertionError):
                self.assertEqual(source_profiles.load(state, row), profile)
        target = source_profiles.path(self.state, profile['digest'])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(profile))
        self.lease['source_profile_ref'] = {'schema': source_profiles.SCHEMA,
                                            'digest': profile['digest']}
        records.save(self.state / 'task-leases' / (self.code + '.json'), self.lease)
        with mock.patch.object(source_profile, 'capture', side_effect=AssertionError):
            self.assertEqual(self.reconcile()['identity'], self.identity_value)

    def test_uncertain_remote_observation_retains_custody(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            with mock.patch.object(close.identity, 'observe', side_effect=OSError('offline')):
                with self.assertRaisesRegex(
                        ValueError, '^terminal remote observation uncertain; custody retained$'):
                    close.reconcile(state, '/unused', 17, wake=lambda _: None)
            self.assertFalse((state / '.task-close').exists())

    def test_positive_pr_is_required_before_remote_observation(self):
        with mock.patch.object(close.identity, 'observe', side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, '^positive terminal PR number required$'):
                close.reconcile(Path('/unused'), '/unused', 0)

    def test_reconcile_completes_shared_lock_task_and_admits_dependent(self):
        plan_slice_id = task_code_from_packet(self.packet)
        self.assertEqual(plan_slice_id, self.code)
        self.lock(self.code, 'shared/file.py', self.number)
        self.lock('FOREIGN', 'foreign/file.py', 31)
        shared = self.tasks / 'locks' / (hashlib.sha256(b'shared/file.py').hexdigest() + '.json')
        reminder = shared.with_suffix('.reminder')
        reminder.write_text('task reminder')
        foreign = self.tasks / 'locks' / (hashlib.sha256(b'foreign/file.py').hexdigest() + '.json')
        foreign_before = foreign.read_bytes()
        unlink_order = []
        original_unlink = Path.unlink

        def record_unlink(path, *args, **kwargs):
            unlink_order.append(path)
            original_unlink(path, *args, **kwargs)

        with mock.patch.object(Path, 'unlink', record_unlink):
            outcome = self.reconcile()
        self.assertEqual(outcome['identity'], self.identity_value)
        self.assertFalse(shared.exists())
        self.assertFalse(reminder.exists())
        self.assertEqual(unlink_order[-2:], [reminder, shared])
        self.assertEqual(foreign.read_bytes(), foreign_before)
        self.assertTrue((self.state / '.task-close' / 'completions' / (outcome['event_id'] + '.json')).is_file())
        self.assertEqual(records.task(self.state, self.code)['phase'], 'terminal')
        dependent = Locks(self.tasks / 'locks', int(time.time()) + 1, [], lambda _: 'OPEN', lambda _: True)
        self.assertEqual(dependent.acquire(plan_slice_id, ['shared/file.py']),
                         [dependent.path('shared/file.py')])
        acquired = {row['path']: row for _, row in dependent.records()}
        self.assertEqual(acquired['shared/file.py']['slice_id'], self.code)

    def test_foreign_same_slice_lock_refuses_without_mutating_any_row(self):
        self.lock(self.code, 'shared/file.py', self.number)
        self.lock(self.code, 'other/shared.py')
        root = self.tasks / 'locks'
        foreign = root / (hashlib.sha256(b'other/shared.py').hexdigest() + '.json')
        foreign_row = json.loads(foreign.read_bytes())
        foreign_row['pr'] = self.number + 1
        foreign.write_text(json.dumps(foreign_row))
        reminder = foreign.with_suffix('.reminder')
        reminder.write_bytes(b'foreign reminder')
        before = {path: path.read_bytes() for path in root.iterdir() if path.is_file()}

        with self.assertRaisesRegex(ValueError, '^foreign Task lock holds custody'):
            self.reconcile()

        after = {path: path.read_bytes() for path in root.iterdir() if path.is_file()}
        self.assertEqual(after, before)
        self.assertFalse((self.state / '.task-close' / 'completions').exists())

    def test_unrelated_corrupt_lock_row_refuses_without_release(self):
        self.lock(self.code, 'shared/file.py', self.number)
        locks = self.tasks / 'locks'
        selected = locks / (hashlib.sha256(b'shared/file.py').hexdigest() + '.json')
        selected_before = selected.read_bytes()
        selected_reminder = selected.with_suffix('.reminder')
        selected_reminder.write_bytes(b'selected reminder')
        corrupt = locks / '000-corrupt.json'
        corrupt.write_bytes(b'{bad')
        with self.assertRaises((ValueError, json.JSONDecodeError)):
            self.reconcile()
        self.assertEqual(selected.read_bytes(), selected_before)
        self.assertEqual(selected_reminder.read_bytes(), b'selected reminder')
        self.assertEqual(corrupt.read_bytes(), b'{bad')
        self.assertFalse((self.state / '.task-close' / 'completions').exists())

    def test_crash_after_lock_unlink_before_fsync_converges(self):
        self.lock(self.code, 'shared/file.py', self.number)
        path = self.tasks / 'locks' / (hashlib.sha256(b'shared/file.py').hexdigest() + '.json')
        reminder = path.with_suffix('.reminder')
        original_row = path.read_bytes()
        original_sync = close._sync_lock_root
        calls = []

        def crash(root):
            calls.append(root)
            if len(calls) == 1:
                raise OSError('injected fsync crash')
            original_sync(root)

        with mock.patch.object(close, '_sync_lock_root', side_effect=crash):
            with self.assertRaisesRegex(OSError, 'injected fsync crash'):
                self.reconcile()
        self.assertFalse(path.exists())
        path.write_bytes(original_row)
        reminder.write_bytes(b'reappeared reminder')
        barrier = records.member(self.state, '.task-close/by-task/' + self.code + '-' + self.generation + '.json')
        key = records.load(barrier)['event_id']
        journal = records.load(records.journal_path(self.state, key))
        self.assertNotIn('locks', journal['steps'])
        self.reconcile()
        self.assertFalse(path.exists())
        self.assertFalse(reminder.exists())
        self.assertIn('locks', records.load(records.journal_path(self.state, key))['steps'])

    def test_projection_directory_sync_retried_when_projection_is_absent(self):
        projection = self.state / 'task-leases' / (self.code + '.md')
        sync = close._sync_projection_root
        with mock.patch.object(close, '_sync_projection_root',
                               side_effect=OSError('injected projection fsync crash')):
            with self.assertRaisesRegex(OSError, 'projection fsync crash'):
                self.reconcile()
        self.assertFalse(projection.exists())
        barrier = records.member(
            self.state, '.task-close/by-task/' + self.code + '-' + self.generation + '.json')
        key = records.load(barrier)['event_id']
        journal = records.load(records.journal_path(self.state, key))
        self.assertNotIn('projection', journal['steps'])
        with mock.patch.object(close, '_sync_projection_root', wraps=sync) as retry_sync:
            self.reconcile()
        retry_sync.assert_called_once_with(projection.parent)
        self.assertIn('projection', records.load(records.journal_path(self.state, key))['steps'])

    def test_mismatching_bound_projection_refuses_and_retains_custody(self):
        projection = self.state / 'task-leases' / (self.code + '.md')
        projection.write_bytes(b'foreign projection bytes\n')
        before = projection.read_bytes()
        wake_calls = []

        with self.assertRaisesRegex(
                ValueError, '^bound Task claim projection differs; custody retained$'):
            self.reconcile(wake_calls.append)

        self.assertTrue(projection.is_file())
        self.assertEqual(projection.read_bytes(), before)
        completions = self.state / '.task-close' / 'completions'
        self.assertFalse(completions.exists())
        self.assertEqual(wake_calls, [])

    def test_crash_after_each_effect_converges_once(self):
        self.lock(self.code, 'shared/file.py', self.number)
        wake_calls = []
        original_save = records.save
        fail_on = {'armed': True}

        def fail_after_task(path, row):
            original_save(path, row)
            if (fail_on['armed'] and Path(path).name == (self.code + '.json') and
                    isinstance(row, dict) and row.get('terminal_event')):
                fail_on['armed'] = False
                raise RuntimeError('creator stopped after Task transition')

        with mock.patch.object(records, 'save', side_effect=fail_after_task):
            with self.assertRaisesRegex(RuntimeError, 'creator stopped'):
                self.reconcile(wake_calls.append)
        self.reconcile(wake_calls.append)
        self.assertEqual(len(wake_calls), 1)
        completion = records.load(next((self.state / '.task-close' / 'completions').glob('*.json')))
        self.assertEqual(wake_calls[0], completion['event_id'])

    def test_intent_projection_completion_and_wake_receipts_resume(self):
        original_save = records.save
        fail = {'intent': True}

        def stop_after_intent(path, row):
            original_save(path, row)
            if fail['intent'] and Path(path).parent.name == 'by-task':
                fail['intent'] = False
                raise RuntimeError('crash after terminal intent')

        with mock.patch.object(records, 'save', side_effect=stop_after_intent):
            with self.assertRaisesRegex(RuntimeError, 'terminal intent'):
                self.reconcile()
        self.reconcile()

        original_unlink = Path.unlink
        projection_crash = {'armed': True}

        def stop_after_projection(path, *args, **kwargs):
            original_unlink(path, *args, **kwargs)
            if projection_crash['armed'] and path.name == self.code + '.md':
                projection_crash['armed'] = False
                raise RuntimeError('crash after projection retirement')

        # A fresh fixture exercises the projection boundary before completion.
        self._initialize_fixture()
        with mock.patch.object(Path, 'unlink', stop_after_projection):
            with self.assertRaisesRegex(RuntimeError, 'projection retirement'):
                self.reconcile()
        self.reconcile()

        self._initialize_fixture()
        completion_crash = {'armed': True}

        def stop_after_completion(path, row):
            original_save(path, row)
            if completion_crash['armed'] and Path(path).parent.name == 'completions':
                completion_crash['armed'] = False
                raise RuntimeError('crash after completion outcome')

        with mock.patch.object(records, 'save', side_effect=stop_after_completion):
            with self.assertRaisesRegex(RuntimeError, 'completion outcome'):
                self.reconcile()
        self.reconcile()

        self._initialize_fixture()
        wake_calls = []
        wake_receipt_crash = {'armed': True}

        def stop_after_wake_receipt(path, row):
            original_save(path, row)
            if wake_receipt_crash['armed'] and 'wake' in row.get('steps', []):
                wake_receipt_crash['armed'] = False
                raise RuntimeError('crash after wake receipt')

        with mock.patch.object(records, 'save', side_effect=stop_after_wake_receipt):
            with self.assertRaisesRegex(RuntimeError, 'wake receipt'):
                self.reconcile(wake_calls.append)
        first_count = len(wake_calls)
        self.reconcile(wake_calls.append)
        self.assertEqual(len(wake_calls), first_count)

    def test_creator_death_boundaries_restart_cleanly(self):
        self.lock(self.code, 'shared/file.py')
        path = self.tasks / 'locks' / (hashlib.sha256(b'shared/file.py').hexdigest() + '.json')
        with self.assertRaisesRegex(ValueError, 'unbound Task lock holds custody'):
            self.reconcile()
        self.assertTrue(path.exists())
        self.assertFalse((self.state / '.task-close' / 'completions').exists())

    def test_creator_death_before_binding_preserves_custody(self):
        self.lease['pr'] = None
        records.save(self.state / 'task-leases' / (self.code + '.json'), self.lease)
        self.lock(self.code, 'shared/file.py')
        path = self.tasks / 'locks' / (hashlib.sha256(b'shared/file.py').hexdigest() + '.json')
        with mock.patch.object(close.identity, 'observe', return_value=self.observed):
            with self.assertRaisesRegex(ValueError, 'retained successful Task PR creation required'):
                close.reconcile(self.state, '/unused', self.number)
        self.assertTrue(path.exists())
        self.assertEqual(records.task(self.state, self.code)['phase'], 'bound')

    def test_distinct_terminal_binding_never_replays_completion(self):
        first = close._event_id(self.identity_value)
        fields = ('repo', 'pr', 'merge_sha', 'generation', 'packet_sha256', 'head', 'branch',
                  'base_repo', 'base_ref', 'terminal')
        for field in fields:
            changed = dict(self.identity_value, **{field: 'f' * (32 if field == 'generation' else 64)
                                                   if field in ('generation', 'packet_sha256')
                                                   else 'changed'})
            with self.subTest(field=field):
                self.assertNotEqual(close._event_id(changed), first)

    def test_lock_ownership_is_exact_or_refuses(self):
        self.lock(self.code, 'shared/file.py', self.number)
        selected = self.tasks / 'locks' / (hashlib.sha256(b'shared/file.py').hexdigest() + '.json')
        before = selected.read_bytes()
        self.admission = {'kind': 'plan-pr-agreement-v1', 'pr': self.number}
        with self.assertRaisesRegex(ValueError, 'agreement-admitted Task lock'):
            self.reconcile()
        self.assertEqual(selected.read_bytes(), before)

        # A legacy unbound row holds custody until the existing recovery path.
        self._initialize_fixture()
        self.lock(self.code, 'shared/file.py')
        selected = self.tasks / 'locks' / (hashlib.sha256(b'shared/file.py').hexdigest() + '.json')
        before = selected.read_bytes()
        with self.assertRaisesRegex(ValueError, '^unbound Task lock holds custody'):
            self.reconcile()
        self.assertEqual(selected.read_bytes(), before)
        self.assertFalse((self.state / '.task-close' / 'completions').exists())

        # A malformed row anywhere in the inventory blocks exact release.
        self._initialize_fixture()
        self.lock(self.code, 'shared/file.py', self.number)
        selected = self.tasks / 'locks' / (hashlib.sha256(b'shared/file.py').hexdigest() + '.json')
        before = selected.read_bytes()
        malformed = self.tasks / 'locks' / 'malformed.json'
        malformed.write_bytes(b'{broken')
        with self.assertRaises((ValueError, json.JSONDecodeError)):
            self.reconcile()
        self.assertEqual(selected.read_bytes(), before)
        self.assertEqual(malformed.read_bytes(), b'{broken')
        self.assertFalse((self.state / '.task-close' / 'completions').exists())

        # A pre-PR legacy row without the current pr field also blocks release.
        self._initialize_fixture()
        self.lock(self.code, 'shared/file.py', self.number)
        selected = self.tasks / 'locks' / (hashlib.sha256(b'shared/file.py').hexdigest() + '.json')
        before = selected.read_bytes()
        legacy_path = self.tasks / 'locks' / (hashlib.sha256(b'legacy/file.py').hexdigest() + '.json')
        legacy_row = {'path': 'legacy/file.py', 'slice_id': self.code,
                      'acquired': '2026-11-24T00:00:00Z'}
        legacy_path.write_text(json.dumps(legacy_row))
        with self.assertRaisesRegex(ValueError, 'unparseable lock'):
            self.reconcile()
        self.assertEqual(selected.read_bytes(), before)
        self.assertEqual(json.loads(legacy_path.read_bytes()), legacy_row)
        self.assertFalse((self.state / '.task-close' / 'completions').exists())

        # A receipt for another generation cannot establish ownership.
        self._initialize_fixture()
        self.lock(self.code, 'shared/file.py', self.number)
        selected = self.tasks / 'locks' / (hashlib.sha256(b'shared/file.py').hexdigest() + '.json')
        before = selected.read_bytes()
        request = {'repo': records.REPO, 'task_code': self.code,
                   'task_generation': 'f' * 32, 'packet_sha256': records.packet(self.lease),
                   'branch': self.lease['branch'], 'head': self.pr['head']['sha'], 'base': 'main'}
        intent = {'phase': 'verified', 'request': {'fixture': True}, 'creation_receipt': 'receipt'}
        records.save(self.state / 'pr-creations' / (self.code + '-' + self.generation + '.json'), intent)
        with mock.patch.object(creation_records, 'request', return_value=request), \
                mock.patch.object(creation_records, 'validate'), \
                mock.patch.object(creation_ready, 'receipt', return_value='receipt'), \
                mock.patch.object(creation_transport, 'verify', return_value=self.number):
            with self.assertRaisesRegex(ValueError, 'retained Task creation receipt differs'):
                close.identity.binding(self.state, self.lease, self.observed)
        self.assertEqual(selected.read_bytes(), before)

        # A lock attributed to a newer/different task slice stays untouched.
        self._initialize_fixture()
        self.lock('OTHER', 'shared/file.py', self.number)
        selected = self.tasks / 'locks' / (hashlib.sha256(b'shared/file.py').hexdigest() + '.json')
        before = selected.read_bytes()
        self.reconcile()
        self.assertEqual(selected.read_bytes(), before)
        self.assertTrue((self.state / '.task-close' / 'completions' /
                         (close._event_id(self.identity_value) + '.json')).is_file())

        self._initialize_fixture()
        self.lock(self.code, 'shared/file.py', self.number)
        selected = self.tasks / 'locks' / (hashlib.sha256(b'shared/file.py').hexdigest() + '.json')
        before = selected.read_bytes()
        self.admission = {'kind': 'retained-task-creation-v1', 'pr': self.number}
        self.reconcile()
        self.assertEqual(selected.exists(), False)

    def test_creation_receipt_requires_matching_task_generation(self):
        request = {'repo': records.REPO, 'task_code': self.code,
                   'task_generation': self.generation, 'packet_sha256': records.packet(self.lease),
                   'branch': self.lease['branch'], 'head': self.pr['head']['sha'], 'base': 'main'}
        intent = {'phase': 'verified', 'request': {'fixture': True}, 'creation_receipt': 'receipt'}
        path = self.state / 'pr-creations' / (self.code + '-' + self.generation + '.json')
        records.save(path, intent)
        with mock.patch.object(creation_records, 'request', return_value=request), \
                mock.patch.object(creation_records, 'validate'), \
                mock.patch.object(creation_ready, 'receipt', return_value='receipt'), \
                mock.patch.object(creation_transport, 'verify', return_value=self.number):
            admitted = close.identity.binding(self.state, self.lease, self.observed)
            self.assertEqual(admitted['kind'], 'retained-task-creation-v1')
            request['task_generation'] = 'f' * 32
            with self.assertRaisesRegex(ValueError, 'retained Task creation receipt differs'):
                close.identity.binding(self.state, self.lease, self.observed)

    def test_agreement_admission_without_candidate_lock_completes(self):
        self.admission = {'kind': 'plan-pr-agreement-v1', 'pr': self.number}
        result = self.reconcile()
        self.assertEqual(result['identity'], self.identity_value)
        self.assertTrue((self.state / '.task-close' / 'completions' /
                         (result['event_id'] + '.json')).is_file())

    def test_close_retains_complete_source_profile_after_terminal_transition(self):
        self.reconcile()
        row = records.task(self.state, self.code)
        self.assertEqual(source_profiles.load(self.state, row), self.profile)
        profile_path = source_profiles.path(self.state, self.profile['digest'])
        profile_path.unlink()
        with self.assertRaisesRegex(ValueError, 'retained complete Task source profile unavailable'):
            self.reconcile()

    def test_close_refuses_missing_or_corrupt_retained_profile(self):
        profile_path = source_profiles.path(self.state, self.profile['digest'])
        profile_path.write_text('{broken')
        with self.assertRaises((ValueError, json.JSONDecodeError)):
            self.reconcile()
        self.assertEqual(records.task(self.state, self.code)['phase'], 'bound')
        self.assertTrue((self.state / 'task-leases' / (self.code + '.md')).exists())
        self.assertFalse((self.state / '.task-close' / 'completions').exists())

    def test_wake_occurs_once_after_durable_completion(self):
        calls = []

        def wake(event_id):
            completion = records.load(records.member(
                self.state, '.task-close/completions/' + event_id + '.json'))
            self.assertEqual(completion['event_id'], event_id)
            if event_id not in calls:
                calls.append(event_id)

        first = self.reconcile(wake)
        second = self.reconcile(wake)
        self.assertEqual(first, second)
        self.assertEqual(calls, [first['event_id']])

    def test_wake_crash_retries_with_durable_event_deduplication(self):
        effects = set()
        attempts = []

        def wake(event_id):
            attempts.append(event_id)
            effects.add(event_id)
            if len(attempts) == 1:
                raise RuntimeError('wake response lost')

        with self.assertRaisesRegex(RuntimeError, 'wake response lost'):
            self.reconcile(wake)
        result = self.reconcile(wake)
        self.assertEqual(len(attempts), 2)
        self.assertEqual(effects, {result['event_id']})

if __name__ == '__main__':
    unittest.main()
