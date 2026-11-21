import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

import claim_snapshot as leases
from pr_lifecycle import claim_mutex


class ClaimSnapshotRevision(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name)
        self.pr = '12'
        self.claim = self.state / f'claimlock-{self.pr}'
        self.claim.mkdir()
        self.generation = 'a' * 32
        (self.claim / 'holder').write_text('khalidWorks 42\n')
        (self.claim / 'generation').write_text(self.generation + '\n')
        (self.claim / 'identity.json').write_text(json.dumps(dict(pid=42, boot='boot-x', created=100.5, observed=100.5)))
        self.holder = dict(host='khalidWorks', pid=42, boot_id='boot-x', start_time=100.5,
                           claim_generation=self.generation)
        self.now = 1_000_000_000_000
        self.clock = mock.patch.object(leases, '_now_ns', lambda: self.now)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self._inventory()

    def tearDown(self): self.tmp.cleanup()

    def _inventory(self):
        (self.state / 'decision-inventory.json').write_text(json.dumps(dict(version=1, generation='ignored', files={})))

    def acquire_locked(self):
        with claim_mutex(self.state): return leases.acquire_locked(self.state, self.pr, self.holder)

    def test_locked_api_and_public_wrapper(self):
        with claim_mutex(self.state):
            first = leases.acquire_locked(self.state, self.pr, self.holder)
            checked = leases.validate_locked(self.state, self.pr, self.holder, first['token'])
            self.assertEqual(first['revision'], checked['revision'])
        with mock.patch.object(leases, 'claim_mutex', wraps=claim_mutex) as mutex:
            renewed = leases.renew(self.state, self.pr, self.holder, first['token'])
            self.assertEqual(mutex.call_count, 1)
        with claim_mutex(self.state):
            released = leases.release_locked(self.state, self.pr, self.holder, first['token'])
        self.assertTrue(released['released'])
        self.assertEqual(renewed['revision'], first['revision'])

    def test_holder_mutations_refuse_without_rewrite(self):
        first = self.acquire_locked()
        path = self.state / f'.claim-lease-{self.pr}.json'
        original = path.read_bytes()
        variants = [('host', 'sknana'), ('pid', 43), ('boot_id', 'other'),
                    ('start_time', 101.0), ('claim_generation', 'b' * 32), ('token', 'bad')]
        for field, value in variants:
            with self.subTest(field=field):
                holder = dict(self.holder); token = first['token']
                if field == 'token': token = value
                else: holder[field] = value
                with claim_mutex(self.state), self.assertRaisesRegex(ValueError, '^wrong holder$'):
                    leases.validate_locked(self.state, self.pr, holder, token)
                self.assertEqual(path.read_bytes(), original)

    def test_expiry_and_strict_validation(self):
        row = self.acquire_locked(); self.now += leases.LEASE_TTL_NS
        with claim_mutex(self.state), self.assertRaisesRegex(ValueError, '^lease expired$'):
            leases.validate_locked(self.state, self.pr, self.holder, row['token'])

    def test_renewal_cap_and_rollback(self):
        row = self.acquire_locked()
        self.now += leases.LEASE_MAX_NS - 10
        with claim_mutex(self.state): renewed = leases.renew_locked(self.state, self.pr, self.holder, row['token'])
        self.assertLessEqual(renewed['expires_at_ns'], row['expires_at_ns'] + leases.LEASE_MAX_NS)
        self.now -= 1
        with claim_mutex(self.state), self.assertRaisesRegex(ValueError, '^lease clock rolled back$'):
            leases.validate_locked(self.state, self.pr, self.holder, row['token'])

    def test_counter_survives_release_and_sync_selection(self):
        first = self.acquire_locked()
        with claim_mutex(self.state): leases.release_locked(self.state, self.pr, self.holder, first['token'])
        row = json.loads((self.state / f'.claim-lease-{self.pr}.json').read_text())
        from state_generation import selected
        self.assertFalse(selected(f'.claim-lease-{self.pr}.json'))
        self.assertEqual(row['revision'], first['revision'])
        second = self.acquire_locked()
        self.assertGreater(second['revision'], first['revision'])

    def test_digest_required_and_owner_scope(self):
        first = self.acquire_locked()
        for name, data in ((f'required-{self.pr}.txt', b'required\n'), (f'owner-scope-{self.pr}', b'scope\n')):
            with self.subTest(name=name):
                path = self.state / name; path.write_bytes(data)
                with claim_mutex(self.state), self.assertRaisesRegex(ValueError, '^lease digest mismatch$'):
                    leases.validate_locked(self.state, self.pr, self.holder, first['token'])
                path.unlink()

    def test_generation_supersedes(self):
        row = self.acquire_locked(); self.generation = 'c' * 32
        (self.claim / 'generation').write_text(self.generation + '\n')
        self.holder['claim_generation'] = self.generation
        with claim_mutex(self.state), self.assertRaisesRegex(ValueError, '^lease superseded$'):
            leases.validate_locked(self.state, self.pr, self.holder, row['token'])

    def test_corrupt_lease_refuses(self):
        path = self.state / f'.claim-lease-{self.pr}.json'; path.write_text('{')
        with claim_mutex(self.state), self.assertRaisesRegex(ValueError, '^lease corrupt$'):
            leases.acquire_locked(self.state, self.pr, self.holder)
        self.assertEqual(path.read_text(), '{')

    def test_real_cli_contract_and_time_refusal(self):
        script = Path(leases.__file__)
        env = dict(os.environ); env.pop('PYTHONPATH', None)
        request = json.dumps(dict(holder=self.holder))
        proc = subprocess.run([sys.executable, '-B', str(script), 'acquire', str(self.state), self.pr],
                              input=request, text=True, capture_output=True, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout); self.assertEqual(set(result), {'ok','revision','digest','expires_at_ns','holder','token'})
        bad = subprocess.run([sys.executable, '-B', str(script), 'acquire', str(self.state), self.pr, '--now'],
                             input=request, text=True, capture_output=True, env=env)
        self.assertEqual((bad.returncode, bad.stderr.strip(), bad.stdout), (1, 'client time refused', ''))


if __name__ == '__main__': unittest.main()
