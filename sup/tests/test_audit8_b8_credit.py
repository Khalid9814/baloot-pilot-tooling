"""Environment credit cannot clear an owner stop or race a claimed round."""
from pathlib import Path
import tempfile
import unittest

SUP = Path(__file__).resolve().parents[1]


class Credit(unittest.TestCase):
    def run_credit(self, stop=None, claim=False):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); state = root / 'baloot-state'; state.mkdir()
            from sup.tests import repair_credit_fixture as fixture
            (state / 'evidence-7.md').write_text('original evidence\n')
            attempts = fixture.seed(root)
            if stop:
                (state / stop).write_text('7 nochange-owner\n' if stop.startswith('ESCALATE') else '2\n')
                # The central stopped epoch is authoritative; each legacy stop
                # remains as an immutable projection whose survival is checked.
                fixture.transact(state, 7, 'stop')
            proof, sha = fixture.credit_proof(root, attempts)
            lease = fixture.claim(root) if claim else None
            before = {p.name: p.read_bytes() for p in state.iterdir()
                      if p.is_file() and p.name != '.claimlock.mutex'}
            result = fixture.credit(root, proof, sha)
            after = {p.name: p.read_bytes() for p in state.iterdir()
                     if p.is_file() and p.name != '.claimlock.mutex'}
            if stop:
                self.assertEqual(result.stderr.strip(), 'credit cannot release a stopped repair checkpoint')
            if claim:
                self.assertIn('maintenance claim unavailable', result.stderr)
                self.assertEqual((state/'claimlock-7/generation').read_text().strip(), lease['generation'])
                fixture.release(root, lease)
            return result, before, after

    def test_F150_owner_stop_and_handled_owner_stop_survive_credit(self):
        for stop in ['ESCALATE-7', 'ESCALATE-7.handled-incident', 'nochange-count-7', 'nochange-real-7']:
            with self.subTest(stop=stop):
                result, before, after = self.run_credit(stop=stop)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(before, after)

    def test_F151_active_claim_rejects_credit_without_mutation(self):
        result, before, after = self.run_credit(claim=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(before, after)

    def test_normal_unclaimed_environment_credit_still_works(self):
        result, _, after = self.run_credit()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(after['fixcount-7'], b'3\n')
        self.assertEqual(after['evidence-7.md'], b'original evidence\n')
        import json
        row = json.loads(after['pr-lifecycle-7.json'])
        self.assertEqual(len(row['rounds']['credits'][0]['request']['attempts']), 2)
        self.assertTrue(row['credit_regate'])

    def test_known_failed_environment_round_credit_requires_fresh_actual_gate(self):
        import hashlib
        from unittest.mock import patch
        from sup.tests import repair_credit_fixture as fixture
        from primary_evidence import seal
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);state=root/'baloot-state';state.mkdir()
            evidence=state/'evidence-7.md'
            evidence.write_text('original failing gate transcript\n')
            seal(evidence,7,'a'*40,'original-failed-gate')
            primary=evidence.read_bytes();identity=Path(str(evidence)+'.identity.json').read_bytes()
            attempts=fixture.seed(root,baseline=2,attempts=1,writer_code=7)
            # A known failed writer is complete, rather than an uncertain
            # timeout. The operator still binds the exact completed attempt.
            row=fixture.load(state,7)
            self.assertEqual(row['rounds']['attempts'][0]['completion']['status'],'completed')
            proof,sha=fixture.credit_proof(root,attempts)
            result=fixture.credit(root,proof,sha)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(evidence.read_bytes(),primary)
            self.assertEqual(Path(str(evidence)+'.identity.json').read_bytes(),identity)
            self.assertEqual((state/'fixcount-7').read_text(),'2\n')
            lease=fixture.claim(root)
            try:
                with self.assertRaisesRegex(ValueError,'fresh bound gate'):
                    fixture.rpc(state,lease,'round-reserve',head='a'*40,inputs_sha256='e'*64,guidance_sha256='-')
                # Only the remote current-head observation is adapted. The
                # primary producer seal and round-regated checks are actual.
                with patch('primary_evidence.current_head',return_value='a'*40):
                    with self.assertRaisesRegex(ValueError,'new gate producer run'):
                        fixture.rpc(state,lease,'round-regated',head='a'*40,
                            run='original-failed-gate',sha256=hashlib.sha256(primary).hexdigest())
                    evidence.write_text('fresh successful gate transcript\n')
                    seal(evidence,7,'a'*40,'fresh-successful-gate')
                    receipt=fixture.rpc(state,lease,'round-regated',head='a'*40,
                        run='fresh-successful-gate',sha256=hashlib.sha256(evidence.read_bytes()).hexdigest())
                self.assertFalse(receipt['round_receipt']['regate_required'])
                admitted=fixture.rpc(state,lease,'round-reserve',head='a'*40,
                                     inputs_sha256='e'*64,guidance_sha256='-')
                self.assertEqual(admitted['round_receipt']['count'],3)
                self.assertTrue(admitted['round_receipt']['attempt'])
            finally:
                fixture.release(root,lease)


if __name__ == '__main__':
    unittest.main()
