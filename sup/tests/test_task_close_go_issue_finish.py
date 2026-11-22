import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from task_close import go, records


class GoIssueFinishTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        self.code, self.generation = 'A6-21', 'a' * 32
        self.profile = {'schema': 'task-source-profile/v2', 'digest': 'b' * 64}
        self.row = {'task_code': self.code, 'generation': self.generation, 'packet': 'packet',
            'identity': {'pid': 123, 'boot': 'boot', 'created': 4}, 'host': 'sknana', 'phase': 'bound',
            'branch': 'pilot/task', 'pr': 17, 'source_profile_ref': {'schema': 'task-source-profile-reference/v1', 'digest': 'b' * 64}}
        self.claim = {'pr': 17, 'generation': 'f' * 32}
        (self.state / 'claimlock-17').mkdir()
        (self.state / 'claimlock-17' / 'generation').write_text(self.claim['generation'] + '\n')
        records.save(self.state / 'task-leases' / (self.code + '.json'), self.row)
        self.session = {'peer': ['192.0.2.1', '1234', '192.0.2.2', '22'], 'issuer_key_sha256': 'c' * 64, 'account': 'khalid'}
        self.profile_provider = lambda *_: self.profile
        self.reservation, challenge = go.begin(self.state, task_code=self.code, generation=self.generation,
            kind='writer', request_token='d' * 64, publication_id='1' * 32,
            session_provider=lambda: self.session, profile_provider=self.profile_provider, claim=self.claim)
        self.message = go.accept(challenge, task_row=self.row, claim=self.claim, profile_provider=self.profile_provider,
            actual_profile_digest='b' * 64, actor=self.row['identity'])

    def issue(self, message=None, **kwargs):
        return go.issue(self.state, self.message if message is None else message, session_provider=lambda: self.session,
            profile_provider=self.profile_provider, **kwargs)

    def completion(self, **kwargs):
        return dict(schema='worker-task-completion/v1', publication_id='1' * 32,
            task_code=self.code, generation=self.generation, actor=self.row['identity'], status='complete', **kwargs)

    def test_MUTATION_ISSUE_CURRENT_TASK_BINDING(self):
        path = self.state / 'task-leases' / (self.code + '.json')
        for key, value in [('task_code', 'A6-22'), ('generation', 'e' * 32),
                           ('packet', 'changed'), ('pr', 18), ('host', 'other'),
                           ('identity', dict(self.row['identity'], pid=124))]:
            with self.subTest(field=key):
                self.setUp()
                path = self.state / 'task-leases' / (self.code + '.json')
                records.save(path, dict(self.row, **{key: value}))
                with self.assertRaisesRegex(ValueError, 'Task GO reservation differs from current Task'):
                    self.issue()
        self.setUp()
        with self.subTest(field='source_profile_sha256'):
            path = self.state / 'task-publications' / self.generation / ('1' * 32 + '.json')
            changed = dict(self.reservation, source_profile_sha256='e' * 64)
            records.save(path, changed)
            message = dict(self.message, challenge=dict(self.message['challenge'], source_profile_sha256='e' * 64))
            with self.assertRaisesRegex(ValueError, 'Task GO reservation differs from current Task'):
                self.issue(message=message)

    def test_MUTATION_ISSUE_RECEIPT_REPLAY(self):
        self.issue()
        receipt = self.state / '.task-close' / 'task-effect-go' / ('1' * 32 + '.json')
        original = records.load(receipt)
        records.save(receipt, dict(original, packet_sha256='e' * 64))
        with self.assertRaisesRegex(ValueError, 'Task GO replay conflicts with durable receipt'):
            self.issue()
        records.save(receipt, original)
        self.issue()
        self.assertEqual(records.load(receipt)['packet_sha256'], self.reservation['packet_sha256'])
        receipt.unlink()
        with self.assertRaisesRegex(ValueError, 'Task GO replay conflicts with durable receipt'):
            self.issue()

    def test_MUTATION_ISSUE_CRASH_RECOVERY(self):
        save = go.records.save
        def crash(path, row):
            save(path, row)
            if Path(path).parent.name == 'task-effect-go':
                raise RuntimeError('crash')
        with mock.patch.object(go.records, 'save', side_effect=crash):
            with self.assertRaisesRegex(RuntimeError, 'crash'):
                self.issue()
        self.issue()
        reservation = records.load(self.state / 'task-publications' / self.generation / ('1' * 32 + '.json'))
        self.assertEqual(reservation['phase'], 'registered')

    def test_MUTATION_FINISH_IDENTICAL_COMPLETION_RETRY(self):
        self.issue()
        first = go.finish(self.state, '1' * 32, self.code, self.generation, self.completion(), self.profile_provider)
        self.assertEqual(go.finish(self.state, '1' * 32, self.code, self.generation, first, self.profile_provider), first)
        for change in ({'actor': dict(self.row['identity'], pid=124)}, {'status': 'failed'}):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'Task GO completion replay differs'):
                go.finish(self.state, '1' * 32, self.code, self.generation, dict(first, **change), self.profile_provider)

    def test_MUTATION_FINISH_CRASH_RECOVERY(self):
        self.issue()
        save = go.records.save
        def crash(path, row):
            save(path, row)
            if Path(path).parent.name == 'worker-completions':
                raise RuntimeError('crash')
        with mock.patch.object(go.records, 'save', side_effect=crash):
            with self.assertRaisesRegex(RuntimeError, 'crash'):
                go.finish(self.state, '1' * 32, self.code, self.generation, self.completion(), self.profile_provider)
        go.finish(self.state, '1' * 32, self.code, self.generation, self.completion(), self.profile_provider)
        self.assertEqual(records.load(self.state / 'task-publications' / self.generation / ('1' * 32 + '.json'))['phase'], 'completed')

    def test_MUTATION_ISSUE_EXPIRY(self):
        with mock.patch.object(go, '_now', return_value=self.reservation['deadline'] + 1):
            with self.assertRaisesRegex(ValueError, 'Task GO reservation phase is unknown'):
                self.issue()

    def test_MUTATION_ISSUE_REGISTERED_CUSTODY_EXPIRY(self):
        self.issue()
        with mock.patch.object(go, '_now', return_value=self.reservation['custody_deadline'] + 1):
            with self.assertRaisesRegex(ValueError, 'Task GO reservation phase is unknown'):
                self.issue()

    def test_MUTATION_RESERVATION_READ_BOUND(self):
        path = self.state / 'task-publications' / self.generation / ('1' * 32 + '.json')
        path.write_bytes(json.dumps(self.reservation).encode() + b' ' * (4 * 1024 * 1024 + 1))
        with self.assertRaisesRegex(ValueError, 'Task GO reservation is corrupt'):
            self.issue()

    def test_MUTATION_ISSUE_SESSION_BINDING(self):
        path = self.state / 'task-publications' / self.generation / ('1' * 32 + '.json')
        for field, value in [('peer', ['192.0.2.9', '1234', '192.0.2.2', '22']),
                             ('issuer_key_sha256', 'd' * 64), ('account', 'other')]:
            with self.subTest(field=field):
                self.setUp()
                path = self.state / 'task-publications' / self.generation / ('1' * 32 + '.json')
                original = records.load(path)
                records.save(path, dict(original, **{field: value}))
                message = self.message
                if field == 'peer':
                    message = dict(self.message, challenge=dict(self.message['challenge'], worker_peer=value))
                with self.assertRaisesRegex(ValueError, '^Task GO authenticated SSH peer differs from reservation$'):
                    self.issue(message=message)
                records.save(path, original)

    def test_MUTATION_ISSUE_CHALLENGE_AND_ACTOR_BINDING(self):
        changed = dict(self.message, challenge=dict(self.message['challenge'], token='e' * 64))
        with self.assertRaisesRegex(ValueError, '^Task GO challenge differs from reservation$'):
            go.issue(self.state, changed, session_provider=lambda: self.session,
                profile_provider=self.profile_provider)
        changed_actor = dict(self.message, actor=dict(self.message['actor'], pid=124))
        with self.assertRaisesRegex(ValueError, '^Task GO challenge differs from reservation$'):
            go.issue(self.state, changed_actor, session_provider=lambda: self.session,
                profile_provider=self.profile_provider)

    def test_MUTATION_ISSUE_RECEIPT_READ_BOUND(self):
        self.issue()
        receipt = self.state / '.task-close' / 'task-effect-go' / ('1' * 32 + '.json')
        receipt.write_bytes(json.dumps(records.load(receipt)).encode() + b' ' * (4 * 1024 * 1024 + 1))
        with self.assertRaisesRegex(ValueError, '^Task GO replay conflicts with durable receipt$'):
            self.issue()

    def test_MUTATION_ISSUER_READ_BOUND(self):
        import base64, os
        with tempfile.TemporaryDirectory() as directory:
            key = Path(directory) / 'id_ed25519.pub'
            key.write_text('ssh-ed25519 ' + base64.b64encode(b'key').decode() + ' ' + 'x' * 5000)
            key.chmod(0o600)
            with self.assertRaisesRegex(ValueError, 'Task GO authenticated peer unavailable'):
                go._issuer(key, expected_uid=os.getuid())

    def test_MUTATION_FINISH_RESERVATION_READ_BOUND(self):
        self.issue()
        paths = [self.state / 'task-publications' / self.generation / ('1' * 32 + '.json'),
                 self.state / '.task-close' / 'task-effect-go' / ('1' * 32 + '.json'),
                 self.state / '.task-close' / 'worker-completions' / ('1' * 32 + '.json')]
        for path in paths:
            with self.subTest(path=path):
                original = path.read_bytes() if path.exists() else None
                path.parent.mkdir(parents=True, exist_ok=True)
                value = records.load(path) if original is not None else self.completion()
                path.write_bytes(json.dumps(value).encode() + b' ' * (4 * 1024 * 1024 + 1))
                expected = ('Task GO reservation is corrupt' if path.parent.name == self.generation
                            else 'Task GO reservation or receipt is missing')
                with self.assertRaisesRegex(ValueError, expected):
                    go.finish(self.state, '1' * 32, self.code, self.generation, self.completion(), self.profile_provider)
                if original is None:
                    path.unlink()
                else:
                    path.write_bytes(original)

    def test_MUTATION_FINISH_COMPLETION_ACTOR(self):
        self.issue()
        good = self.completion()
        changed = dict(good, actor=dict(self.row['identity'], pid=124))
        with self.assertRaisesRegex(ValueError, '^Task GO completion identity differs$'):
            go.finish(self.state, '1' * 32, self.code, self.generation, changed, self.profile_provider)

    def test_MUTATION_FINISH_COMPLETION_IDENTITY(self):
        self.issue()
        good = self.completion()
        for changed in (dict(good, publication_id='2' * 32),
                        dict(good, task_code='A6-22'), dict(good, generation='e' * 32)):
            with self.subTest(completion=changed):
                self.setUp()
                self.issue()
                with self.assertRaisesRegex(ValueError, '^Task GO completion identity differs$'):
                    go.finish(self.state, '1' * 32, self.code, self.generation, changed, self.profile_provider)

    def test_MUTATION_FINISH_BINDING_DIFFERS(self):
        for key, value in [('packet', 'changed'), ('pr', 18), ('host', 'other'),
                           ('identity', dict(self.row['identity'], pid=124))]:
            with self.subTest(field=key):
                self.setUp()
                self.issue()
                path = self.state / 'task-leases' / (self.code + '.json')
                records.save(path, dict(self.row, **{key: value}))
                with self.assertRaisesRegex(ValueError, '^Task GO reservation differs from current Task$'):
                    go.finish(self.state, '1' * 32, self.code, self.generation,
                        self.completion(), self.profile_provider)

    def test_MUTATION_FINISH_RECEIPT_BINDING(self):
        for field, value in [('publication_id', '2' * 32), ('task_code', 'A6-22'),
                             ('generation', 'e' * 32), ('packet_sha256', 'e' * 64)]:
            with self.subTest(field=field):
                self.setUp()
                self.issue()
                path = self.state / '.task-close' / 'task-effect-go' / ('1' * 32 + '.json')
                original = records.load(path)
                records.save(path, dict(original, **{field: value}))
                with self.assertRaisesRegex(ValueError, '^Task GO reservation or receipt is missing$'):
                    go.finish(self.state, '1' * 32, self.code, self.generation,
                        self.completion(), self.profile_provider)

    def test_MUTATION_FINISH_RECEIPT_AUTHORIZATION_BINDING_FIELDS(self):
        changed = {
            'schema': 'task-effect-go-receipt/v2', 'publication_id': '2' * 32,
            'task_code': 'A6-22', 'generation': 'e' * 32, 'packet_sha256': 'e' * 64,
            'pr': 18, 'source_profile_sha256': 'f' * 64,
            'peer': ['192.0.2.9', '1234', '192.0.2.2', '22'],
            'issuer_key_sha256': 'd' * 64, 'account': 'other',
            'actor': dict(self.row['identity'], pid=124),
            'challenge': dict(self.message['challenge'], token='e' * 64),
        }
        for field, value in changed.items():
            variants = (('conflicting', value), ('missing', None))
            for variant, replacement in variants:
                for replay in (False, True):
                    with self.subTest(field=field, variant=variant, replay=replay):
                        self.setUp()
                        self.issue()
                        completion = self.completion()
                        receipt_path = self.state / '.task-close' / 'task-effect-go' / ('1' * 32 + '.json')
                        if replay:
                            completion = go.finish(self.state, '1' * 32, self.code, self.generation,
                                completion, self.profile_provider)
                        receipt = records.load(receipt_path)
                        if replacement is None:
                            receipt.pop(field)
                        else:
                            receipt[field] = replacement
                        records.save(receipt_path, receipt)
                        with self.assertRaisesRegex(ValueError, '^Task GO reservation or receipt is missing$'):
                            go.finish(self.state, '1' * 32, self.code, self.generation,
                                completion, self.profile_provider)

    def test_MUTATION_FINISH_PHASE_AND_COMPLETION_REQUIRED(self):
        self.issue()
        path = self.state / 'task-publications' / self.generation / ('1' * 32 + '.json')
        reservation = records.load(path)
        records.save(path, dict(reservation, phase='expired'))
        with self.assertRaisesRegex(ValueError, '^Task GO reservation phase is unknown$'):
            go.finish(self.state, '1' * 32, self.code, self.generation,
                self.completion(), self.profile_provider)
        records.save(path, dict(reservation, phase='completed'))
        with self.assertRaisesRegex(ValueError, '^Task GO completion replay differs$'):
            go.finish(self.state, '1' * 32, self.code, self.generation,
                self.completion(), self.profile_provider)


if __name__ == '__main__':
    unittest.main()
