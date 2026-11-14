"""Environment credit cannot clear an owner stop or race a claimed round."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SUP = Path(__file__).resolve().parents[1]


class Credit(unittest.TestCase):
    def run_credit(self, stop=None, claim=False):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); state = root / 'baloot-state'; state.mkdir()
            (state / 'fixcount-7').write_text('5\n')
            (state / 'evidence-7.md').write_text('original evidence\n')
            if stop:
                (state / stop).write_text('7 nochange-owner\n' if stop.startswith('ESCALATE') else '2\n')
            if claim:
                (state / 'claimlock-7').mkdir()
                (state / 'claimlock-7/holder').write_text(f'khalidWorks {os.getpid()}\n')
            before = {p.name: p.read_bytes() for p in state.iterdir() if p.is_file()}
            script = root / 'credit.sh'
            from shutil import copyfile
            (root/'sup').mkdir(exist_ok=True)
            for helper in ('plan_owner.py','plan_records.py','plan_branches.py','owner-ledger-chain.py','owner_channel.py','pr_lifecycle.py','owner_continuation.py','continuation_record.py','resource-lifetime.sh','resource_lifetime.py','lease-publish.py','claim_identity.py','primary_evidence.py','publication_fence.py'):
                copyfile(SUP.parent/'sup'/helper,root/'sup'/helper)
            script.write_text((SUP / 'env-credit.sh').read_text().replace('/home/khalid/work/baloot-autopilot3', str(root)))
            result = subprocess.run(['bash', str(script), '7', '2', 'environment repaired'], capture_output=True, text=True)
            after = {p.name: p.read_bytes() for p in state.iterdir() if p.is_file() and p.name != '.claimlock.mutex'}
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
        self.assertIn(b'checks-infra', after['evidence-7.md'])


if __name__ == '__main__':
    unittest.main()
