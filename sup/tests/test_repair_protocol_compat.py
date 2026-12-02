"""Old workers cannot cross an adopted accounting boundary without negotiation."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from sup.tests import repair_credit_fixture as fixture
from repair_lifecycle.records import lease_identity, REPAIR_PROTOCOL

SUP=Path(__file__).resolve().parents[1]


class Protocol(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name);self.state=self.root/'baloot-state';self.state.mkdir()
        fixture.seed(self.root,baseline=4,attempts=0)
        self.env=fixture.environment(self.state)

    def command(self,*args):
        return subprocess.run(['bash',str(self.root/'sup/claim.sh'),*args],
                              env=self.env,capture_output=True,text=True,timeout=40)

    def publication(self,lease,name):
        command=[sys.executable,str(self.root/'sup/lease-publish.py'),'--state',str(self.state),
                 '--pr','7','--host',lease['host'],'--pid',str(lease['pid']),
                 '--generation',lease['generation'],'--lease-token','--',sys.executable,'-c',
                 'from pathlib import Path;import sys;Path(sys.argv[1]).write_text("actual effect")',str(self.root/name)]
        env = dict(self.env, CLAIM_TOKEN=lease['token'])
        return subprocess.run(command, env=env, capture_output=True, text=True, timeout=40)

    def test_actual_legacy_claim_is_refused_before_adopted_pr_custody(self):
        before=(self.state/'pr-lifecycle-7.json').read_bytes()
        result=self.command('claim','7','khalidWorks',str(os.getpid()))
        self.assertNotEqual(result.returncode,0)
        self.assertIn('protocol upgrade required',result.stderr)
        self.assertFalse((self.state/'claimlock-7').exists())
        self.assertEqual((self.state/'pr-lifecycle-7.json').read_bytes(),before)
        self.assertEqual((self.state/'fixcount-7').read_text(),'4\n')

    def test_current_negotiation_metadata_and_last_permitted_writer_publish(self):
        lease=fixture.claim(self.root)
        try:
            record=json.loads((self.state/'claimlock-7/repair-protocol.json').read_text())
            self.assertEqual(record,dict(protocol=REPAIR_PROTOCOL,lease=lease_identity(self.state,7,lease)))
            before=(self.state/'pr-lifecycle-7.json').read_bytes()
            checked=self.command('check','7',lease['host'],str(lease['pid']),lease['generation'])
            self.assertEqual(checked.returncode,0,checked.stderr)
            metadata=self.publication(lease,'metadata')
            self.assertEqual(metadata.returncode,0,metadata.stderr)
            self.assertTrue((self.root/'metadata').exists())
            self.assertEqual((self.state/'pr-lifecycle-7.json').read_bytes(),before)
            attempt=fixture.rpc(self.state,lease,'round-reserve',head='a'*40,inputs_sha256='b'*64,guidance_sha256='-')['round_receipt']['attempt']
            step=fixture.rpc(self.state,lease,'round-step',attempt=attempt,head='a'*40,prompt_sha256='b'*64,flow='prep-fix',ordinal=1,guidance_sha256='-')
            self.assertTrue(step['round_receipt']['launch'])
            writer=self.publication(lease,'writer')
            self.assertEqual(writer.returncode,0,writer.stderr)
            self.assertTrue((self.root/'writer').exists())
            fixture.rpc(self.state,lease,'round-complete',attempt=attempt,head='a'*40,status='completed')
            self.assertEqual((self.state/'fixcount-7').read_text(),'5\n')
            self.assertEqual(len(fixture.load(self.state,7)['rounds']['attempts']),1)
        finally:fixture.release(self.root,lease)

    def test_missing_or_wrong_claim_protocol_blocks_check_publication_and_round_rpc(self):
        lease=fixture.claim(self.root)
        path=self.state/'claimlock-7/repair-protocol.json';current=json.loads(path.read_text())
        before=(self.state/'pr-lifecycle-7.json').read_bytes()
        try:
            for mode in ('missing','different-generation','value-only'):
                with self.subTest(mode=mode):
                    if mode=='missing':path.unlink(missing_ok=True)
                    elif mode=='value-only':path.write_text(json.dumps(dict(protocol=REPAIR_PROTOCOL)))
                    else:path.write_text(json.dumps(dict(protocol=REPAIR_PROTOCOL,lease=dict(current['lease'],generation='0'*32))))
                    checked=self.command('check','7',lease['host'],str(lease['pid']),lease['generation'])
                    self.assertNotEqual(checked.returncode,0)
                    effect=self.publication(lease,'forbidden')
                    self.assertNotEqual(effect.returncode,0)
                    self.assertFalse((self.root/'forbidden').exists())
                    with self.assertRaisesRegex(ValueError,'protocol upgrade required'):
                        fixture.rpc(self.state,lease,'round-view')
                    self.assertEqual((self.state/'pr-lifecycle-7.json').read_bytes(),before)
        finally:fixture.release(self.root,lease)

    def test_actual_cloud_metadata_claim_negotiates_without_spending(self):
        before=(self.state/'pr-lifecycle-7.json').read_bytes()
        shell='source '+shlex.quote(str(SUP/'cloud_review/claims.sh'))+'\nreview_claim 7 || exit $?\n[ -n "$REVIEW_CLAIM_GENERATION" ] || exit 9\nreview_release\n'
        result=subprocess.run(['bash','-c',shell],env=dict(self.env,A=str(self.root),S=str(self.state)),capture_output=True,text=True,timeout=40)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertFalse((self.state/'claimlock-7').exists())
        self.assertEqual((self.state/'pr-lifecycle-7.json').read_bytes(),before)

    def test_active_legacy_claim_requires_drain_before_explicit_adoption(self):
        # A separate unadopted PR's genuine old claim is retained, never reset.
        (self.state/'fixcount-8').write_text('3\n')
        old=self.command('claim','8','khalidWorks',str(os.getpid()))
        self.assertEqual(old.returncode,0,old.stderr)
        try:
            denied=self.command('adopt-accounting','8','khalidWorks',str(os.getpid()))
            self.assertNotEqual(denied.returncode,0)
            self.assertEqual((self.state/'claimlock-8/generation').read_text().strip(),old.stdout.strip())
            self.assertEqual((self.state/'fixcount-8').read_text(),'3\n')
            self.assertFalse((self.state/'pr-lifecycle-8.json').exists())
        finally:self.command('release','8','khalidWorks',str(os.getpid()),old.stdout.strip())
