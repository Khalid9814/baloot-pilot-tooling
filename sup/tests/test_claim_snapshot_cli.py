import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import json
import hashlib
import os
import subprocess
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'sup' / 'claim_snapshot.py'
HOLDER = dict(host='khalidWorks', pid=42, boot_id='boot-x', start_time=100.5,
              claim_generation='a' * 32)


class ClaimSnapshotCLI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        claim = self.state / 'claimlock-17'
        claim.mkdir()
        (claim / 'holder').write_text('khalidWorks 42\n')
        (claim / 'generation').write_text('a' * 32 + '\n')
        (claim / 'identity.json').write_text(json.dumps(dict(pid=42, boot='boot-x', created=100.5)))
        import decision_inventory
        decision_inventory.publish_current(self.state)
        self.env = dict(os.environ)
        self.env.pop('PYTHONPATH', None)
        self.env['PYTHONPATH'] = str(ROOT / 'sup')

    def call(self, op, obj=None, *, extra=(), raw=None):
        data = raw if raw is not None else json.dumps(obj or {}).encode()
        return subprocess.run([sys.executable, '-B', str(SCRIPT), op, str(self.state), '17', *extra],
                              input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              env=self.env, timeout=10)

    def result(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, b'')
        return json.loads(proc.stdout)

    def request(self, token=None):
        row = {'holder': HOLDER}
        if token is not None:
            row['token'] = token
        return row

    def test_real_cli_acquire_renew_validate_release_and_reacquire(self):
        acquired = self.result(self.call('acquire', self.request()))
        self.assertEqual(set(acquired), {'ok','revision','digest','expires_at_ns','holder','token'})
        renewed = self.result(self.call('renew', self.request(acquired['token'])))
        checked = self.result(self.call('validate', self.request(acquired['token'])))
        self.assertEqual(renewed['revision'], acquired['revision'])
        self.assertEqual(checked['digest'], acquired['digest'])
        released = self.result(self.call('release', self.request(acquired['token'])))
        self.assertEqual(released, {'ok': True, 'revision': acquired['revision'], 'released': True})
        record = json.loads((self.state / '.claim-lease-17.json').read_text())
        self.assertIsNone(record['holder']); self.assertIsNone(record['token_sha256'])
        self.assertIsNone(record['digest']); self.assertEqual(record['expires_at_ns'], 0)
        fresh = self.result(self.call('acquire', self.request()))
        self.result(self.call('release', self.request(fresh['token'])))
        third = self.result(self.call('acquire', self.request()))
        self.assertEqual(third['revision'], acquired['revision'] + 2)
        self.assertGreater(third['revision'], fresh['revision'])
        self.assertNotEqual(fresh['token'], acquired['token'])

    def test_wrong_token_and_repeated_release_refuse_without_mutation(self):
        acquired = self.result(self.call('acquire', self.request()))
        path = self.state / '.claim-lease-17.json'
        before = path.read_bytes()
        proc = self.call('release', self.request('wrong'))
        self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (1, b'', b'wrong holder\n'))
        self.assertEqual(path.read_bytes(), before)
        self.result(self.call('release', self.request(acquired['token'])))
        proc = self.call('release', self.request(acquired['token']))
        self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (1, b'', b'wrong holder\n'))

    def test_wrong_token_renew_and_validate_refuse(self):
        self.result(self.call('acquire', self.request()))
        for operation in ('renew', 'validate'):
            with self.subTest(operation=operation):
                proc = self.call(operation, self.request('wrong'))
                self.assertEqual((proc.returncode, proc.stdout, proc.stderr),
                                 (1, b'', b'wrong holder\n'))

    def test_same_holder_acquire_refuses_without_mutation(self):
        acquired = self.result(self.call('acquire', self.request()))
        path = self.state / '.claim-lease-17.json'; before = path.read_bytes()
        proc = self.call('acquire', self.request())
        self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (1, b'', b'lease already held\n'))
        self.assertEqual(path.read_bytes(), before)

    def test_malformed_requests_have_one_refusal(self):
        accepted = json.dumps(self.request(), separators=(',', ':')).encode()
        over_cap = accepted + b' ' * (64 * 1024 + 1 - len(accepted))
        cases = [('malformed', b'{'), ('utf8', b'\xff'),
                 ('deep', ('[' * 20000 + ']' * 20000).encode()),
                 ('over-cap', over_cap),
                 ('missing-holder', b'{}'), ('extra-field', json.dumps(dict(holder=HOLDER, extra=1)).encode()),
                 ('missing-token', json.dumps(dict(holder=HOLDER)).encode())]
        for name, raw in cases:
            with self.subTest(case=name):
                op = 'renew' if name == 'missing-token' else 'acquire'
                proc = self.call(op, raw=raw)
                self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (1, b'', b'lease request invalid\n'))

    def test_malformed_arity_refuses_before_legacy_installer(self):
        proc = subprocess.run([sys.executable, '-B', str(SCRIPT), 'unknown-operation', str(self.state)],
                              input=b'{}', stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              env=self.env, timeout=10)
        self.assertEqual((proc.returncode, proc.stdout, proc.stderr),
                         (1, b'', b'lease request invalid\n'))

    def test_recovery_refusal_precedes_lease_creation_and_valid_recovery_proceeds(self):
        journal = self.state / '.state-install.json'
        journal.write_text('{garbage')
        proc = self.call('acquire', self.request())
        self.assertEqual((proc.returncode, proc.stdout, proc.stderr),
                         (1, b'', b'state installation pending recovery\n'))
        self.assertFalse((self.state / '.claim-lease-17.json').exists())

        # An empty prepared transaction is a valid recoverable journal.
        directory = '.state-install-' + 'a' * 32
        members = {}
        binding = hashlib.sha256(json.dumps(dict(directory=directory, members=members),
                                            sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        journal.write_text(json.dumps(dict(version=2, phase='prepared', directory=directory,
                                           members=members, binding_sha256=binding)))
        acquired = self.result(self.call('acquire', self.request()))
        self.assertTrue(acquired['ok'])
        self.assertFalse(journal.exists())

    def test_cli_release_at_expiry_refuses(self):
        acquired = self.result(self.call('acquire', self.request()))
        path = self.state / '.claim-lease-17.json'
        row = json.loads(path.read_text())
        now = __import__('time').time_ns()
        row['issued_at_ns'] = now - 10_000_000_000
        row['expires_at_ns'] = now - 1
        row['max_expires_at_ns'] = now + 1_000_000_000
        row['last_server_time_ns'] = now - 2
        path.write_text(json.dumps(row))
        proc = self.call('release', self.request(acquired['token']))
        self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (1, b'', b'lease expired\n'))

    def test_cli_renew_expiry_and_digest_refusals(self):
        expired = self.result(self.call('acquire', self.request()))
        path = self.state / '.claim-lease-17.json'
        row = json.loads(path.read_text())
        now = __import__('time').time_ns()
        row['issued_at_ns'] = now - 10_000_000_000
        row['expires_at_ns'] = now - 1
        row['max_expires_at_ns'] = now + 1_000_000_000
        row['last_server_time_ns'] = now - 2
        path.write_text(json.dumps(row))
        proc = self.call('renew', self.request(expired['token']))
        self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (1, b'', b'lease expired\n'))

        path.unlink()
        active = self.result(self.call('acquire', self.request()))
        (self.state / 'required-17.txt').write_text('test\tconstraint\n')
        proc = self.call('renew', self.request(active['token']))
        self.assertEqual((proc.returncode, proc.stdout, proc.stderr),
                         (1, b'', b'lease digest mismatch\n'))

    def test_cli_release_does_not_require_unchanged_digest(self):
        acquired = self.result(self.call('acquire', self.request()))
        (self.state / 'required-17.txt').write_text('changed\tconstraint\n')
        released = self.result(self.call('release', self.request(acquired['token'])) )
        self.assertEqual(released, {'ok': True, 'revision': acquired['revision'], 'released': True})

    def test_client_time_refused(self):
        for obj, extra in ((self.request(), ('--now',)), ({**self.request(), 'time': 1}, ())):
            proc = self.call('acquire', obj, extra=extra)
            self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (1, b'', b'client time refused\n'))

    def test_fifo_identity_refuses_without_blocking(self):
        acquired = self.result(self.call('acquire', self.request()))
        identity = self.state / 'claimlock-17' / 'identity.json'
        identity.unlink(); os.mkfifo(identity)
        keeper = os.open(identity, os.O_RDWR | os.O_NONBLOCK)
        try:
            proc = self.call('validate', self.request(acquired['token']))
            self.assertEqual((proc.returncode, proc.stdout, proc.stderr),
                             (1, b'', b'claim process identity is unavailable\n'))
        finally:
            os.close(keeper)

    def test_lock_retry_uses_nonblocking_until_deadline(self):
        import claim_lease_cli
        ticks = iter((0.0, 0.2, 0.4, 30.0))
        calls = []
        with mock.patch.object(claim_lease_cli.fcntl, 'flock', side_effect=lambda fd, flags: (calls.append(flags), (_ for _ in ()).throw(BlockingIOError()))[1]), \
             mock.patch.object(claim_lease_cli.time, 'monotonic', side_effect=lambda: next(ticks)), \
             mock.patch.object(claim_lease_cli.time, 'sleep') as sleeper:
            with self.assertRaisesRegex(ValueError, '^claim mutex busy$'):
                with claim_lease_cli._mutex(self.state):
                    pass
        self.assertEqual(calls, [claim_lease_cli.fcntl.LOCK_EX | claim_lease_cli.fcntl.LOCK_NB] * 3)
        self.assertEqual(sleeper.call_count, 2)

    def test_legacy_three_arguments_and_missing_snapshot(self):
        proc = subprocess.run([sys.executable, '-B', str(SCRIPT), 'missing-snapshot', str(self.state), '17'],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env, timeout=10)
        self.assertEqual(proc.returncode, 1)
        self.assertIn(b'authoritative snapshot not installed:', proc.stderr)
        self.assertNotEqual(proc.stderr, b'lease request invalid\n')


if __name__ == '__main__':
    unittest.main()
