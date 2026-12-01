"""Environment accounting after a chained, incident-bound owner continuation."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from sup.tests import owner_fixture

ROOT=Path(__file__).resolve().parents[2]


class ContinuedCredit(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name); self.state=self.root/'baloot-state'; self.state.mkdir()
        from sup.tests import repair_credit_fixture as fixture
        self.fixture = fixture
        self.attempts = fixture.seed(self.root, baseline=5, attempts=1, checkpoint=True)
        self.stop=self.state/'ESCALATE-7'
        self.stop.rename(self.state/'ESCALATE-7.handled-owner-continue')
        self.stop=self.state/'ESCALATE-7.handled-owner-continue'
        self.counter=self.state/'nochange-real-7'; self.counter.write_text('2\n')
        self.marker=self.state/'owner-continue-7'
        self.script=self.root/'sup/env-credit.sh'
        # Consume a genuine positive chained checkpoint decision before credit.
        # A later denial/wrong binding must still be rechecked by maintenance.
        from unittest.mock import patch
        with patch.dict(os.environ, self.env()):
            row = fixture.transact(self.state, 7, 'check')
        self.assertFalse(row['stopped'])
        self.proof, self.proof_sha = fixture.credit_proof(self.root, self.attempts)

    def env(self, *, wrong=False, revoke=False, broken=False, renew=False):
        digest=self.fixture.load(self.state,7)['incident_sha256']
        question=f'Continue repairs for Khalid9814/baloot-platform #7 after checkpoint=6 for 1 additional rounds incident sha256={"b"*64 if wrong else digest}?'
        self.marker.write_text(json.dumps(dict(operation='continue',repo='Khalid9814/baloot-platform',pr=7,checkpoint=6,allowance=1,incident_sha256=digest,evidence_url='ledger:2026-11-12T01:01:00Z' if renew else 'ledger:2026-11-12T01:00:00Z')))
        row=f'- 2026-11-12T01:00:00Z OWNER chat CONTINUE-7-{digest} Question: «{question}» Answer verbatim: «yes»\n'
        if revoke or renew: row+=f'- 2026-11-12T01:01:00Z OWNER chat CONTINUE-7-{digest} Question: «{question}» Answer verbatim: «{"no" if revoke else "yes"}»\n'
        env=self.fixture.environment(self.state,**owner_fixture.write(self.root,row));env['BALOOT_OWNER_LEDGER']=env['LEDGER']
        if broken:(self.root/'chain.tsv').write_text('broken chain\n')
        return env

    def run_credit(self, **kw):
        env=self.env(**kw)
        if kw.get('renew'):
            from unittest.mock import patch
            with patch.dict(os.environ,env):
                self.assertFalse(self.fixture.transact(self.state,7,'check')['stopped'])
        return self.fixture.credit(self.root,self.proof,self.proof_sha,env=env)

    def test_G112_later_chained_incident_continuation_allows_credit_and_retains_stop(self):
        original=self.stop.read_bytes(); r=self.run_credit()
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual((self.state/'fixcount-7').read_text(),'5\n')
        self.assertEqual(self.stop.read_bytes(),original)
        self.assertFalse((self.state/'evidence-7.md').exists())
        row=self.fixture.load(self.state,7)
        self.assertEqual(row['rounds']['credits'][0]['request']['attempts'],self.attempts)
        self.assertTrue(row['credit_regate'])

    def test_G112_newer_chained_affirmative_supersedes_previous_continuation(self):
        r=self.run_credit(renew=True)
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual((self.state/'fixcount-7').read_text(),'5\n')

    def test_G112_unrelated_revoked_and_broken_chain_continuations_refuse(self):
        for kw in (dict(wrong=True),dict(revoke=True),dict(broken=True)):
            with self.subTest(kw=kw):
                r=self.run_credit(**kw)
                self.assertNotEqual(r.returncode,0)
                self.assertTrue(any(reason in r.stderr for reason in ('continuation','chain','checkpoint','policy')),r.stderr)
                self.assertEqual((self.state/'fixcount-7').read_text(),'6\n')
                self.assertFalse((self.state/'evidence-7.md').exists())

    def test_G112_new_incident_or_new_counter_rejects_old_continuation(self):
        # mtime is not authority: harmless clock changes retain the same
        # grant. Changed incident bytes must refuse without mutating charges.
        for p in (self.stop,self.counter):
            with self.subTest(path=p.name):
                os.utime(p,(2000000000,2000000000))
                from unittest.mock import patch
                with patch.dict(os.environ,self.env()):
                    row=self.fixture.transact(self.state,7,'check')
                self.assertFalse(row['stopped'])
                self.assertEqual((self.state/'fixcount-7').read_text(),'6\n')
                os.utime(p,(1,1))
        self.stop.rename(self.state/'ESCALATE-7')
        self.stop=self.state/'ESCALATE-7'
        self.stop.write_text('7 SCOPE_UPDATE_REQUIRED new incident content\n')
        before={p.name:p.read_bytes() for p in self.state.iterdir() if p.is_file()}
        r=self.run_credit()
        self.assertNotEqual(r.returncode,0)
        self.assertEqual(r.stderr.strip(),'new policy incident requires a distinct disposition')
        self.assertEqual((self.state/'fixcount-7').read_text(),'6\n')
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.state.iterdir() if p.is_file()})

    def test_G112_new_canonical_round_checkpoint_refuses_prior_continuation_credit(self):
        from unittest.mock import patch
        env=self.env()
        with patch.dict(os.environ,env):
            lease=self.fixture.claim(self.root)
            try:
                attempt=self.fixture.rpc(self.state,lease,'round-reserve',head='d'*40,
                    inputs_sha256='e'*64,guidance_sha256='-')['round_receipt']['attempt']
                self.assertTrue(self.fixture.rpc(self.state,lease,'round-step',attempt=attempt,
                    head='d'*40,prompt_sha256='e'*64,ordinal=1,flow='prep-fix',
                    guidance_sha256='-')['round_receipt']['launch'])
                self.fixture.rpc(self.state,lease,'round-complete',attempt=attempt,
                    head='d'*40,status='completed')
                checkpoint=self.fixture.rpc(self.state,lease,'checkpoint',kind='nochange',inputs_sha256='f'*64)
                self.assertTrue(checkpoint['stopped'])
            finally:
                self.fixture.release(self.root,lease)
        before={p.name:p.read_bytes() for p in self.state.iterdir() if p.is_file()}
        result=self.fixture.credit(self.root,self.proof,self.proof_sha,env=env)
        self.assertNotEqual(result.returncode,0)
        self.assertEqual(result.stderr.strip(),'continuation incident differs')
        self.assertEqual((self.state/'fixcount-7').read_text(),'7\n')
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.state.iterdir() if p.is_file()})



if __name__=='__main__': unittest.main()
