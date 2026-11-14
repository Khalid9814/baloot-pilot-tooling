"""Environment accounting after a chained, incident-bound owner continuation."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from sup.tests import owner_fixture

ROOT=Path(__file__).resolve().parents[2]


class ContinuedCredit(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name); self.state=self.root/'baloot-state'; self.state.mkdir()
        (self.root/'sup').mkdir()
        for name in ('plan_owner.py','plan_records.py','plan_branches.py','owner-ledger-chain.py','owner_channel.py'):
            shutil.copyfile(ROOT/'sup'/name,self.root/'sup'/name)
        from shutil import copyfile
        (self.root/'sup').mkdir(exist_ok=True)
        for helper in ('plan_owner.py','plan_records.py','plan_branches.py','owner-ledger-chain.py','pr_lifecycle.py','owner_continuation.py','continuation_record.py','resource-lifetime.sh','resource_lifetime.py','lease-publish.py','claim_identity.py','primary_evidence.py','publication_fence.py'):
            copyfile(ROOT/'sup'/helper,self.root/'sup'/helper)
        self.stop=self.state/'ESCALATE-7.handled-owner-continue'; self.stop.write_text('7 nochange-owner evidence-7.md\n')
        self.counter=self.state/'nochange-real-7'; self.counter.write_text('2\n')
        self.marker=self.state/'owner-continue-7'; self.marker.write_text('5\n')
        (self.state/'fixcount-7').write_text('6\n')
        for p in (self.stop,self.counter):os.utime(p,(1,1))
        os.utime(self.marker,(2,2))
        self.script=self.root/'credit.sh'
        self.script.write_text((ROOT/'sup/env-credit.sh').read_text().replace('/home/khalid/work/baloot-autopilot3',str(self.root)))

    def env(self, *, wrong=False, revoke=False, broken=False, renew=False):
        digest=hashlib.sha256(hashlib.sha256(self.stop.read_bytes()).hexdigest().encode()).hexdigest()
        question=f'Continue repairs for Khalid9814/baloot-platform #7 after checkpoint=6 for 1 additional rounds incident sha256={"b"*64 if wrong else digest}?'
        self.marker.write_text(json.dumps(dict(operation='continue',repo='Khalid9814/baloot-platform',pr=7,checkpoint=6,allowance=1,incident_sha256=digest,evidence_url='ledger:2026-11-12T01:01:00Z' if renew else 'ledger:2026-11-12T01:00:00Z')))
        row=f'- 2026-11-12T01:00:00Z OWNER chat CONTINUE-7-{digest} Question: «{question}» Answer verbatim: «yes»\n'
        if revoke or renew: row+=f'- 2026-11-12T01:01:00Z OWNER chat CONTINUE-7-{digest} Question: «{question}» Answer verbatim: «{"no" if revoke else "yes"}»\n'
        env=dict(os.environ,**owner_fixture.write(self.root,row));env['BALOOT_OWNER_LEDGER']=env['LEDGER']
        if broken:(self.root/'chain.tsv').write_text('broken chain\n')
        return env

    def run_credit(self, **kw):
        return subprocess.run(['bash',str(self.script),'7','1','unrelated environment defect repaired'],
                              env=self.env(**kw),capture_output=True,text=True,timeout=10)

    def test_G112_later_chained_incident_continuation_allows_credit_and_retains_stop(self):
        original=self.stop.read_bytes(); r=self.run_credit()
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual((self.state/'fixcount-7').read_text(),'5\n')
        self.assertEqual(self.stop.read_bytes(),original)
        self.assertIn('checks-infra',(self.state/'evidence-7.md').read_text())

    def test_G112_newer_chained_affirmative_supersedes_previous_continuation(self):
        r=self.run_credit(renew=True)
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual((self.state/'fixcount-7').read_text(),'5\n')

    def test_G112_unrelated_revoked_and_broken_chain_continuations_refuse(self):
        for kw in (dict(wrong=True),dict(revoke=True),dict(broken=True)):
            with self.subTest(kw=kw):
                r=self.run_credit(**kw)
                self.assertNotEqual(r.returncode,0)
                self.assertIn('no-change',r.stderr)
                self.assertEqual((self.state/'fixcount-7').read_text(),'6\n')
                self.assertFalse((self.state/'evidence-7.md').exists())

    def test_G112_new_incident_or_new_counter_rejects_old_continuation(self):
        # Marker age alone is never authority, and a new no-change observation
        # after the referenced owner response requires another incident decision.
        for p in (self.stop,self.counter):
            with self.subTest(path=p.name):
                os.utime(p,(2000000000,2000000000))
                r=self.run_credit()
                self.assertNotEqual(r.returncode,0)
                self.assertEqual((self.state/'fixcount-7').read_text(),'6\n')
                os.utime(p,(1,1))
        self.stop.rename(self.state/'ESCALATE-7')
        # Active escalations must be resolved/archived before credit.
        r=subprocess.run(['bash',str(self.script),'7','1','environment repaired'],capture_output=True,text=True)
        self.assertNotEqual(r.returncode,0)
        self.assertEqual((self.state/'fixcount-7').read_text(),'6\n')


if __name__=='__main__': unittest.main()
